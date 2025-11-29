import sounddevice as sd
import soundfile as sf
import numpy as np
import pvporcupine
from faster_whisper import WhisperModel
import torch
import torchaudio
from resemblyzer import VoiceEncoder, preprocess_wav
import requests
from datetime import datetime
import os
import base64
import threading
from concurrent.futures import ThreadPoolExecutor, as_completed
import dotenv
import logging
import asyncio
import sys
from pathlib import Path

# Load environment variables BEFORE importing other modules
dotenv.load_dotenv()

# Add parent directory to path for including support modules
parent_dir = Path(__file__).parent.parent
sys.path.insert(0, str(parent_dir))

from support.audio_device import resolve_audio_device, print_device_info
from websocket_audio_server import WebSocketAudioServer
from audio_stream_manager import AudioStreamManager

# -----------------------------
# Logging Configuration
# -----------------------------
SCRIPT_DIR = os.path.dirname(os.path.abspath(__file__))
LOG_FILE = os.path.join(SCRIPT_DIR, "voice_assistant.log")

logging.basicConfig(
    level=logging.INFO,
    format='%(asctime)s - %(levelname)s - %(message)s',
    handlers=[
        logging.FileHandler(LOG_FILE, mode='w'),
        logging.StreamHandler()
    ]
)
logger = logging.getLogger(__name__)


# -----------------------------
# Configuration
# -----------------------------
logger.info("=== Starting Voice Assistant Session ===")

SAMPLE_RATE = 16000
CHUNK_SIZE = 512
STOP_SILENCE_SEC = 2.0
PRE_BUFFER_SEC = 1.0
MIN_RECORDING_SEC = 3.0
MAX_RECORDING_SEC = 45.0
WEBHOOK_URL = os.getenv("WEBHOOK_URL")
ACCESS_KEY = os.getenv("PORCUPINE_ACCESS_KEY")

WEBSOCKET_SERVER_HOST = os.getenv("WEBSOCKET_SERVER_HOST", "0.0.0.0")
WEBSOCKET_SERVER_PORT = int(os.getenv("WEBSOCKET_SERVER_PORT", "8765"))

logger.info(f"WebSocket Server - listening on: {WEBSOCKET_SERVER_HOST}:{WEBSOCKET_SERVER_PORT}")

# -----------------------------
# Initialize models
# -----------------------------
porcupine = pvporcupine.create(
    access_key=ACCESS_KEY,
    keyword_paths=[os.path.join(SCRIPT_DIR, "resources", "Hey-Dude_en_windows_v3_0_0.ppn")],
)

logger.info(f"CUDA available: {torch.cuda.is_available()}")
if torch.cuda.is_available():
    logger.info(f"CUDA device: {torch.cuda.get_device_name()}")
    try:
        test_tensor = torch.tensor([1.0]).cuda()
        logger.info("CUDA test successful")
        model = WhisperModel("medium", device="cuda", compute_type="float16")
        logger.info("Using GPU for Whisper (float16)")
    except Exception as e:
        logger.error(f"GPU initialization failed: {e}")
        model = WhisperModel("medium", device="cpu", compute_type="int8")
        logger.info("Falling back to CPU for Whisper (int8)")
else:
    logger.info("CUDA not available, using CPU for Whisper (int8)")
    model = WhisperModel("medium", device="cpu", compute_type="int8")

vad_model, utils = torch.hub.load('snakers4/silero-vad', 'silero_vad', force_reload=False)
(get_speech_timestamps, _, _, _, _) = utils
logger.info("Silero VAD model loaded")

encoder = VoiceEncoder()
speaker_db = {}
logger.info("Resemblyzer voice encoder initialized")

# -----------------------------
# Helper functions
# -----------------------------
def is_speech(audio_chunk):
    tensor = torch.tensor(audio_chunk, dtype=torch.float32)
    speech_segments = get_speech_timestamps(
        tensor, 
        vad_model, 
        sampling_rate=SAMPLE_RATE,
        threshold=0.27,
        min_speech_duration_ms=200,
        max_speech_duration_s=float('inf'), 
        min_silence_duration_ms=250,
        window_size_samples=512,
        speech_pad_ms=50
    )
    return len(speech_segments) > 0

def identify_speaker(wav_file):
    pass

def send_to_n8n(speaker, text, wav_file, wake_time=None, device_id=None, device_name=None, ws_server=None, loop=None):
    try:
        logger.info(f"Sending to webhook - Device: {device_name or 'local'}, Speaker: {speaker}, Text: {text}")
        
        # If you want to send audio data, uncomment below!
        # with open(wav_file, "rb") as f:
        #     audio_data = f.read()
        
        # audio_base64 = base64.b64encode(audio_data).decode('utf-8')
        
        payload = {
            'speaker': speaker,
            'text': text,
            # 'audio': audio_base64,  # Uncomment if audio sending is needed
            'timestamp': datetime.now().isoformat(),
            'device_id': device_id or 'local',
            'device_name': device_name or 'local'
        }

        # Send success feedback to client
        if ws_server and device_id:
            success_file = os.path.join(SCRIPT_DIR, "resources", "success.wav")
            if loop:
                asyncio.run_coroutine_threadsafe(
                    ws_server.send_audio_feedback(device_id, success_file),
                    loop
                )
            else:
                logger.warning("No event loop available for success feedback")
        else:
            logger.warning("No WebSocket client connected - skipping success feedback")
        
        headers = {'Content-Type': 'application/json'}
        response = requests.post(WEBHOOK_URL, json=payload, headers=headers, timeout=30)
        
        if wake_time:
            elapsed = (datetime.now() - wake_time).total_seconds()
            logger.info(f"[{elapsed:.2f}s] Webhook response: {response.status_code}")
        else:
            logger.info(f"Webhook response: {response.status_code}")
            
        if response.status_code == 200:
            logger.info("Audio successfully sent to webhook. Checking for audio response...")
            response_data = response.json()
            if response_data.get("data"):
                logger.info("Sending audio response from webhook to client")
                if ws_server and device_id:
                    # Send TTS response to client
                    play_audio_to_client(response_data.get("data"), device_id, ws_server, loop)
                else:
                    logger.warning("No WebSocket client connected - skipping audio response")
        else:
            logger.error(f"Webhook error: {response.status_code} - {response.text}")
            if ws_server and device_id:
                error_file = os.path.join(SCRIPT_DIR, "resources", "error.wav")
                if loop:
                    asyncio.run_coroutine_threadsafe(
                        ws_server.send_audio_feedback(device_id, error_file),
                        loop
                    )
                else:
                    logger.warning("No event loop available for error feedback")
            else:
                logger.warning("No WebSocket client connected - skipping error feedback")
    
    except Exception as e:
        if wake_time:
            elapsed = (datetime.now() - wake_time).total_seconds()
            logger.error(f"[{elapsed:.2f}s] Error sending to n8n: {e}")
        else:
            logger.error(f"Error sending to n8n: {e}")
        
        if ws_server and device_id:
            error_file = os.path.join(SCRIPT_DIR, "resources", "error.wav")
            if loop:
                asyncio.run_coroutine_threadsafe(
                    ws_server.send_audio_feedback(device_id, error_file),
                    loop
                )
            else:
                logger.warning("No event loop available for error feedback")
        else:
            logger.warning("No WebSocket client connected - skipping error feedback")
        raise

def play_audio_to_client(b64_data, device_id, ws_server, loop=None):
    """Send TTS audio response to a specific client."""
    if not b64_data:
        return
    
    try:
        # Send audio response to client (schedule in event loop)
        if loop:
            asyncio.run_coroutine_threadsafe(
                ws_server.send_audio_to_client(device_id, 'audio_response', b64_data),
                loop
            )
            logger.info(f"Sent TTS audio response to client {device_id}")
        else:
            logger.error("No event loop available to send audio to client")
    except Exception as e:
        logger.error(f"Error sending audio to client: {e}")

# -----------------------------
# Main loop - Multi-device server
# -----------------------------
async def main():
    """WebSocket server - accept multiple client connections."""
    logger.info("Starting WebSocket server...")
    
    # Create WebSocket server
    ws_server = WebSocketAudioServer(
        host=WEBSOCKET_SERVER_HOST,
        port=WEBSOCKET_SERVER_PORT,
        samplerate=SAMPLE_RATE,
        blocksize=CHUNK_SIZE
    )
    
    await ws_server.start()
    
    # Webhook handler for multi-device
    async def webhook_handler(device_id, device_name, text, wav_file):
        """Handle webhook calls from audio processors."""
        loop = asyncio.get_event_loop()
        await loop.run_in_executor(
            None,
            send_to_n8n,
            "unknown_speaker",  # speaker
            text,
            wav_file,
            None,  # wake_time
            device_id,
            device_name,
            ws_server,  # Pass WebSocket server for audio routing
            loop  # Pass event loop for thread-safe coroutine scheduling
        )
    
    # Prepare models dict
    models = {
        'porcupine': porcupine,
        'vad_model': vad_model,
        'vad_utils': utils,
        'whisper_model': model,
        'encoder': encoder
    }
    
    # Prepare config dict
    config = {
        'SAMPLE_RATE': SAMPLE_RATE,
        'CHUNK_SIZE': CHUNK_SIZE,
        'STOP_SILENCE_SEC': STOP_SILENCE_SEC,
        'PRE_BUFFER_SEC': PRE_BUFFER_SEC,
        'MIN_RECORDING_SEC': MIN_RECORDING_SEC,
        'MAX_RECORDING_SEC': MAX_RECORDING_SEC
    }
    
    # Create stream manager
    stream_manager = AudioStreamManager(
        server=ws_server,
        models=models,
        webhook_handler=webhook_handler,
        config=config
    )
    
    # Start stream manager
    await stream_manager.start()

# -----------------------------
# Entry point
# -----------------------------
if __name__ == "__main__":
    try:
        asyncio.run(main())
    except KeyboardInterrupt:
        logger.info("\nShutting down...")
    except Exception as e:
        logger.error(f"Fatal error: {e}")
        raise

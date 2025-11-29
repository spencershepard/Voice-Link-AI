import asyncio
import websockets
import sounddevice as sd
import soundfile as sf
import numpy as np  
import sys
import os
import json
import base64
from pathlib import Path
from dotenv import load_dotenv
import logging

# Add parent directory to path for including support modules
parent_dir = Path(__file__).parent.parent
sys.path.insert(0, str(parent_dir))

from support.audio_device import resolve_audio_device
from support.encryption import encrypt_data, decrypt_data, load_key_from_base64

# Setup logging
logging.basicConfig(
    level=logging.INFO,
    format='%(asctime)s - %(levelname)s - %(message)s'
)
logger = logging.getLogger(__name__)

load_dotenv()

WEBSOCKET_SERVER_HOST = os.environ.get('WEBSOCKET_SERVER_HOST', 'localhost')
WEBSOCKET_SERVER_PORT = os.environ.get('WEBSOCKET_SERVER_PORT', '8765')
WEBSOCKET_URL = f"ws://{WEBSOCKET_SERVER_HOST}:{WEBSOCKET_SERVER_PORT}"

# Load encryption key
ENCRYPTION_KEY_B64 = os.environ.get('ENCRYPTION_KEY')
ENCRYPTION_KEY = None
if ENCRYPTION_KEY_B64:
    try:
        ENCRYPTION_KEY = load_key_from_base64(ENCRYPTION_KEY_B64)
        logger.info("✅ Encryption enabled - audio data will be encrypted")
    except Exception as e:
        logger.error(f"Failed to load encryption key: {e}")
        logger.error("Audio encryption will be DISABLED")
else:
    logger.warning("⚠️ No ENCRYPTION_KEY in .env - audio will be sent unencrypted!")

logging.info(f"WebSocket Server Host: {WEBSOCKET_SERVER_HOST}")
logging.info(f"WebSocket Server Port: {WEBSOCKET_SERVER_PORT}")

class RealAudioClient:
    """WebSocket client that streams from configured microphone."""
    
    def __init__(
        self,
        server_url: str = f"ws://{WEBSOCKET_SERVER_HOST}:{WEBSOCKET_SERVER_PORT}",
        device_id: str = "test_client",
        device_name: str = "Test Audio Client"
    ):
        self.server_url = server_url
        self.device_id = device_id
        self.device_name = device_name
        
        # Audio settings (will be configured after device detection)
        self.channels = 1
        self.blocksize = 512
        
        self.websocket = None
        self.stream = None
        self.running = False
        self.loop = None  # Event loop reference for audio callback
        
        # Get input device and gain from .env
        device_name = os.getenv('INPUT_AUDIO_DEVICE_NAME')
        self.mic_gain = float(os.getenv('MIC_GAIN', '1.0'))
        logger.info(f"Looking for audio device: {device_name}")
        logger.info(f"Microphone gain: {self.mic_gain}x")
        
        # Get output device from .env
        output_device_name = os.getenv('OUTPUT_AUDIO_DEVICE_NAME')
        logger.info(f"Looking for output audio device: {output_device_name}")
        
        device_index = resolve_audio_device(device_name, device_type='input')
        if device_index is None and device_name:
            logger.error(f"Could not find device: {device_name}")
            logger.info("Available devices:")
            for i, dev in enumerate(sd.query_devices()):
                if dev['max_input_channels'] > 0:
                    logger.info(f"  [{i}] {dev['name']}")
            sys.exit(1)
        
        self.device_index = device_index
        if device_index is not None:
            logger.info(f"Using input device [{device_index}]: {sd.query_devices(device_index)['name']}")
        else:
            logger.info("Using default input device")
        
        # Get output device
        output_device_index = resolve_audio_device(output_device_name, device_type='output')
        if output_device_index is None and output_device_name:
            logger.error(f"Could not find output device: {output_device_name}")
            logger.info("Available output devices:")
            for i, dev in enumerate(sd.query_devices()):
                if dev['max_output_channels'] > 0:
                    logger.info(f"  [{i}] {dev['name']}")
            sys.exit(1)
        
        self.output_device_index = output_device_index
        if output_device_index is not None:
            logger.info(f"Using output device [{output_device_index}]: {sd.query_devices(output_device_index)['name']}")
        else:
            logger.info("Using default output device")
        
        # Detect and use a supported sample rate
        self.samplerate = self._get_supported_samplerate()

    
    def _get_supported_samplerate(self):
        """Detect a supported sample rate for the audio device."""
        # Common sample rates to try, in order of preference
        preferred_rates = [16000, 32000, 8000, 44100, 48000, 22050]
        
        device_info = sd.query_devices(self.device_index, 'input')
        default_rate = int(device_info['default_samplerate'])
        
        logger.info(f"Device default sample rate: {default_rate} Hz")
        
        # Try preferred rates first
        for rate in preferred_rates:
            try:
                sd.check_input_settings(
                    device=self.device_index,
                    channels=self.channels,
                    dtype=np.float32,
                    samplerate=rate
                )
                logger.info(f"Selected sample rate: {rate} Hz")
                return rate
            except sd.PortAudioError:
                continue
        
        # If none of the preferred rates work, try the device default
        try:
            sd.check_input_settings(
                device=self.device_index,
                channels=self.channels,
                dtype=np.float32,
                samplerate=default_rate
            )
            logger.info(f"Using device default sample rate: {default_rate} Hz")
            return default_rate
        except sd.PortAudioError:
            logger.error(f"Device default sample rate {default_rate} Hz not supported")
        
        # Last resort: return 16000 and let it fail with a clear error
        logger.error("Could not find a supported sample rate")
        return 16000
    
    def audio_callback(self, indata, frames, time_info, status):
        """Called by sounddevice when audio data is available."""
        if status:
            logger.warning(f"Audio callback status: {status}")
        
        if self.websocket and self.running and self.loop:
            # Apply gain and convert to 16-bit PCM
            gained_audio = indata * self.mic_gain
            audio_data = (gained_audio * 32767).astype(np.int16).tobytes()
            
            # Schedule coroutine in the event loop (thread-safe)
            asyncio.run_coroutine_threadsafe(self.send_audio(audio_data), self.loop)
    
    async def send_audio(self, audio_data):
        """Send audio data to WebSocket server (encrypted if key is available)."""
        try:
            if self.websocket:
                # Encrypt audio data if encryption key is available
                if ENCRYPTION_KEY:
                    try:
                        encrypted_data = encrypt_data(audio_data, ENCRYPTION_KEY)
                        await self.websocket.send(encrypted_data)
                        logger.debug(f"Sent encrypted audio: {len(audio_data)} -> {len(encrypted_data)} bytes")
                    except Exception as e:
                        logger.error(f"Encryption failed: {e}")
                        # Don't send unencrypted data as fallback for security
                        return
                else:
                    # Send unencrypted (backward compatibility)
                    await self.websocket.send(audio_data)
        except Exception as e:
            logger.error(f"Error sending audio: {e}")
    
    def play_sound_file(self, file_path):
        """Play a sound file directly to configured output device."""
        try:
            data, samplerate = sf.read(file_path)
            sd.play(data, samplerate, device=self.output_device_index)
            sd.wait()
            logger.info(f"Played sound file: {file_path}")
        except Exception as e:
            logger.error(f"Error playing sound file {file_path}: {e}")
    
    def play_audio_base64(self, b64_data):
        """Play audio from base64 encoded data."""
        if not b64_data:
            return
        
        try:
            import tempfile
            from datetime import datetime
            
            # Decode base64 audio data
            audio_data = base64.b64decode(b64_data)
            
            # Create temporary file
            temp_file = tempfile.NamedTemporaryFile(
                delete=False, 
                suffix='.wav',
                prefix=f'audio_response_{datetime.now().strftime("%Y%m%d_%H%M%S")}_'
            )
            temp_file.write(audio_data)
            temp_file.close()
            
            # Play the audio
            data, samplerate = sf.read(temp_file.name)
            sd.play(data, samplerate, device=self.output_device_index)
            sd.wait()
            
            # Clean up
            try:
                os.remove(temp_file.name)
            except Exception as cleanup_error:
                logger.warning(f"Could not delete temp file {temp_file.name}: {cleanup_error}")
            
            logger.info("Played audio response from server")
        except Exception as e:
            logger.error(f"Error playing base64 audio: {e}")
    
    async def handle_audio_message(self, message):
        """Handle audio response message from server."""
        try:
            data = json.loads(message)
            msg_type = data.get('type')
            
            if msg_type == 'audio_feedback':
                # Feedback sound (wake, success, error)
                audio_b64 = data.get('audio')
                if audio_b64:
                    # Decrypt if encryption is enabled
                    if ENCRYPTION_KEY:
                        try:
                            encrypted_data = base64.b64decode(audio_b64)
                            decrypted_data = decrypt_data(encrypted_data, ENCRYPTION_KEY)
                            audio_b64 = base64.b64encode(decrypted_data).decode('utf-8')
                            logger.debug(f"Decrypted audio feedback: {len(encrypted_data)} -> {len(decrypted_data)} bytes")
                        except Exception as e:
                            logger.error(f"Failed to decrypt audio feedback: {e}")
                            return
                    
                    # Run in executor to not block event loop
                    loop = asyncio.get_running_loop()
                    await loop.run_in_executor(None, self.play_audio_base64, audio_b64)
                    
            elif msg_type == 'audio_response':
                # TTS response from Home Assistant
                audio_b64 = data.get('audio')
                if audio_b64:
                    # Decrypt if encryption is enabled
                    if ENCRYPTION_KEY:
                        try:
                            encrypted_data = base64.b64decode(audio_b64)
                            decrypted_data = decrypt_data(encrypted_data, ENCRYPTION_KEY)
                            audio_b64 = base64.b64encode(decrypted_data).decode('utf-8')
                            logger.debug(f"Decrypted audio response: {len(encrypted_data)} -> {len(decrypted_data)} bytes")
                        except Exception as e:
                            logger.error(f"Failed to decrypt audio response: {e}")
                            return
                    
                    loop = asyncio.get_running_loop()
                    await loop.run_in_executor(None, self.play_audio_base64, audio_b64)
                    
            else:
                logger.info(f"Server message: {message}")
                
        except json.JSONDecodeError:
            # Not a JSON message, log it
            logger.info(f"Server message (non-JSON): {message}")
        except Exception as e:
            logger.error(f"Error handling audio message: {e}")
    
    def start_microphone(self):
        """Start capturing audio from microphone."""
        self.stream = sd.InputStream(
            samplerate=self.samplerate,
            channels=self.channels,
            blocksize=self.blocksize,
            dtype=np.float32,
            callback=self.audio_callback,
            device=self.device_index
        )
        self.stream.start()
        logger.info(f"Microphone started: {self.samplerate}Hz, {self.channels}ch, {self.blocksize} samples")
    
    def stop_microphone(self):
        """Stop the microphone input stream."""
        if self.stream:
            self.stream.stop()
            self.stream.close()
            self.stream = None
            logger.info("Microphone stopped")
    
    async def connect_and_stream(self):
        """Connect to WebSocket server and stream audio."""
        # Store event loop reference for audio callback
        self.loop = asyncio.get_running_loop()
        
        retry_delay = 5
        
        while True:
            try:
                logger.info(f"Connecting to {self.server_url}...")
                
                async with websockets.connect(
                    self.server_url,
                    ping_interval=20,
                    ping_timeout=10
                ) as websocket:
                    self.websocket = websocket
                    logger.info(f"Connected to server!")
                    
                    # Send handshake with device info (as JSON)
                    handshake = {
                        'device_id': self.device_id,
                        'device_name': self.device_name,
                        'samplerate': self.samplerate,
                        'channels': self.channels,
                        'dtype': 'int16'
                    }
                    await websocket.send(json.dumps(handshake))
                    logger.info(f"Sent handshake: {handshake}")
                    
                    # Start microphone
                    self.running = True
                    self.start_microphone()
                    
                    # Keep connection alive
                    try:
                        async for message in websocket:
                            # Handle messages from server (audio responses, feedback)
                            if isinstance(message, str):
                                await self.handle_audio_message(message)
                            elif isinstance(message, bytes):
                                # Binary audio data (alternative to base64 JSON)
                                logger.debug(f"Received binary audio data: {len(message)} bytes")
                    except asyncio.CancelledError:
                        raise
                    except Exception as e:
                        logger.error(f"Error in receive loop: {e}")
                        raise
            
            except asyncio.CancelledError:
                logger.info("Client cancelled")
                break
            
            except Exception as e:
                logger.error(f"Connection error: {e}")
                logger.info(f"Reconnecting in {retry_delay} seconds...")
                await asyncio.sleep(retry_delay)
            
            finally:
                self.running = False
                self.stop_microphone()
                self.websocket = None

async def main():
    """Main entry point."""
    import argparse
    
    parser = argparse.ArgumentParser(description='Voice assistant WebSocket client')
    parser.add_argument(
        '--url',
        default=WEBSOCKET_URL,
        help=f'WebSocket server URL (default: {WEBSOCKET_URL})'
    )
    parser.add_argument(
        '--device-id',
        default='real_audio_client',
        help='Device ID (default: real_audio_client)'
    )
    parser.add_argument(
        '--device-name',
        default='Real Audio Client',
        help='Device name (default: Real Audio Client)'
    )
    
    args = parser.parse_args()
    
    logger.info("=" * 60)
    logger.info("Real Audio Device WebSocket Client")
    logger.info("=" * 60)
    logger.info(f"Server URL: {args.url}")
    logger.info(f"Device ID: {args.device_id}")
    logger.info(f"Device Name: {args.device_name}")
    logger.info("=" * 60)
    
    client = RealAudioClient(
        server_url=args.url,
        device_id=args.device_id,
        device_name=args.device_name
    )
    
    try:
        await client.connect_and_stream()
    except KeyboardInterrupt:
        logger.info("\nShutting down...")
    finally:
        client.stop_microphone()

if __name__ == "__main__":
    asyncio.run(main())

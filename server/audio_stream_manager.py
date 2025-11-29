"""
Audio Stream Manager

Manages multiple concurrent audio streams from different devices.
Each stream runs independently with its own wake word detection,
VAD, and processing pipeline.
"""

import asyncio
import numpy as np
import logging
from datetime import datetime
from concurrent.futures import ThreadPoolExecutor
import threading
import json
from scipy import signal

logger = logging.getLogger(__name__)


class AudioStreamProcessor:
    """
    Processes audio from a single device/client.
    
    Runs wake word detection, VAD, speech recording, and transcription
    for one audio source independently.
    """
    
    def __init__(self, client, porcupine, vad_model, vad_utils, whisper_model, 
                 encoder, webhook_handler, config, websocket_server=None):
        self.client = client
        self.device_id = client.device_id
        self.device_name = client.device_name
        
        # Models
        self.porcupine = porcupine
        self.vad_model = vad_model
        self.get_speech_timestamps = vad_utils[0]
        self.whisper_model = whisper_model
        self.encoder = encoder
        
        # Handlers
        self.webhook_handler = webhook_handler
        self.websocket_server = websocket_server
        
        # Configuration
        self.config = config
        self.SAMPLE_RATE = config['SAMPLE_RATE']  # Target rate: 16000 Hz
        self.CHUNK_SIZE = config['CHUNK_SIZE']
        self.STOP_SILENCE_SEC = config['STOP_SILENCE_SEC']
        self.PRE_BUFFER_SEC = config['PRE_BUFFER_SEC']
        self.MIN_RECORDING_SEC = config['MIN_RECORDING_SEC']
        self.MAX_RECORDING_SEC = config['MAX_RECORDING_SEC']
        
        # Client sample rate tracking
        self.client_sample_rate = None  # Will be determined from handshake
        self.needs_resampling = False
        
        # Resampling buffer - accumulates samples until we have CHUNK_SIZE for Porcupine
        self.resample_buffer = []
        
        # State
        self.audio_buffer = []
        self.pre_buffer = []
        self.triggered = False
        self.last_speech_time = datetime.now()
        self.wake_time = None
        self.pre_buffer_size = int(self.PRE_BUFFER_SEC * self.SAMPLE_RATE)
        
        self.running = False
        self.stats = {
            'wake_words_detected': 0,
            'recordings_processed': 0,
            'transcriptions': 0,
            'chunks_resampled': 0
        }
    
    def is_speech(self, audio_chunk):
        """Check if audio chunk contains speech using VAD."""
        import torch
        
        tensor = torch.tensor(audio_chunk, dtype=torch.float32)
        speech_segments = self.get_speech_timestamps(
            tensor,
            self.vad_model,
            sampling_rate=self.SAMPLE_RATE,
            threshold=0.27,
            min_speech_duration_ms=200,
            max_speech_duration_s=float('inf'),
            min_silence_duration_ms=250,
            window_size_samples=512,
            speech_pad_ms=50
        )
        return len(speech_segments) > 0
    
    def resample_audio(self, audio_data):
        """
        Resample audio from client sample rate to target sample rate (16kHz).
        
        Args:
            audio_data: numpy array of int16 audio samples
            
        Returns:
            numpy array of int16 audio samples at target sample rate
        """
        if not self.needs_resampling or self.client_sample_rate is None:
            return audio_data
        
        if self.client_sample_rate == self.SAMPLE_RATE:
            return audio_data
        
        try:
            # Convert to float for resampling
            audio_float = audio_data.astype(np.float32)
            
            # Calculate number of output samples
            num_output_samples = int(len(audio_float) * self.SAMPLE_RATE / self.client_sample_rate)
            
            # Resample using scipy.signal.resample
            resampled = signal.resample(audio_float, num_output_samples)
            
            # Convert back to int16
            resampled_int16 = resampled.astype(np.int16)
            
            self.stats['chunks_resampled'] += 1
            
            return resampled_int16
            
        except Exception as e:
            logger.error(f"[{self.device_name}] Error resampling audio: {e}")
            # Return original data if resampling fails
            return audio_data
    
    def parse_client_metadata(self, handshake_data):
        """
        Parse client handshake to extract sample rate and audio format.
        
        Args:
            handshake_data: String or dict containing client metadata
        """
        try:
            # Try to parse as JSON
            if isinstance(handshake_data, str):
                # Try parsing as JSON first
                if handshake_data.startswith('{'):
                    metadata = json.loads(handshake_data)
                else:
                    # Fallback: try evaluating as Python dict
                    metadata = eval(handshake_data)
            else:
                metadata = handshake_data
            
            # Extract sample rate
            client_rate = metadata.get('samplerate', self.SAMPLE_RATE)
            self.client_sample_rate = int(client_rate)
            
            # Determine if resampling is needed
            self.needs_resampling = (self.client_sample_rate != self.SAMPLE_RATE)
            
            if self.needs_resampling:
                logger.info(
                    f"[{self.device_name}] Client sample rate: {self.client_sample_rate} Hz, "
                    f"will resample to {self.SAMPLE_RATE} Hz"
                )
            else:
                logger.info(
                    f"[{self.device_name}] Client sample rate matches target: {self.SAMPLE_RATE} Hz, "
                    f"no resampling needed"
                )
                
        except Exception as e:
            logger.warning(
                f"[{self.device_name}] Could not parse client metadata: {e}. "
                f"Assuming sample rate = {self.SAMPLE_RATE} Hz"
            )
            self.client_sample_rate = self.SAMPLE_RATE
            self.needs_resampling = False
    
    async def process_audio_stream(self):
        """Main audio processing loop for this device."""
        logger.info(f"[{self.device_name}] Audio processor started")
        self.running = True
        
        # Log resampling status on first iteration
        first_iteration = True
        
        try:
            while self.running and self.client.connected:
                # Get audio chunk from client's queue
                audio_data = self.client.get_audio(timeout=0.1)
                
                if audio_data is None:
                    await asyncio.sleep(0.01)
                    continue
                
                # Convert bytes to numpy array
                pcm_array = np.frombuffer(audio_data, dtype=np.int16)
                
                # Log resampling info on first audio chunk
                if first_iteration:
                    if self.needs_resampling:
                        logger.info(
                            f"[{self.device_name}] Resampling enabled: "
                            f"{self.client_sample_rate} Hz -> {self.SAMPLE_RATE} Hz"
                        )
                    else:
                        logger.info(f"[{self.device_name}] No resampling needed (native {self.SAMPLE_RATE} Hz)")
                    first_iteration = False
                
                # Resample if necessary (client sent at different sample rate)
                if self.needs_resampling:
                    pcm_array = self.resample_audio(pcm_array)
                    # Add to resample buffer
                    self.resample_buffer.extend(pcm_array)
                else:
                    # No resampling needed, add directly to buffer
                    self.resample_buffer.extend(pcm_array)
                
                # Process chunks of exactly CHUNK_SIZE (512 samples for Porcupine)
                while len(self.resample_buffer) >= self.CHUNK_SIZE:
                    # Extract exactly CHUNK_SIZE samples
                    chunk = np.array(self.resample_buffer[:self.CHUNK_SIZE], dtype=np.int16)
                    self.resample_buffer = self.resample_buffer[self.CHUNK_SIZE:]
                    
                    # Maintain pre-buffer for wake word detection
                    if not self.triggered:
                        self.pre_buffer.extend(chunk)
                        if len(self.pre_buffer) > self.pre_buffer_size:
                            self.pre_buffer = self.pre_buffer[-self.pre_buffer_size:]
                    else:
                        self.audio_buffer.extend(chunk)
                    
                    # Wake word detection
                    if not self.triggered:
                        if self.porcupine.process(chunk) >= 0:
                            self.wake_time = datetime.now()
                            self.stats['wake_words_detected'] += 1
                            logger.info(f"[{self.device_name}] Wake word detected! (Total: {self.stats['wake_words_detected']})")
                            
                            # Send wake sound to client
                            if self.websocket_server:
                                import os
                                wake_file = os.path.join(os.path.dirname(os.path.abspath(__file__)), "resources", "wake.wav")
                                asyncio.create_task(self.websocket_server.send_audio_feedback(self.device_id, wake_file))
                            
                            self.triggered = True
                            self.audio_buffer = self.pre_buffer + list(chunk)
                            self.pre_buffer = []
                            self.last_speech_time = datetime.now()
                        continue
                    
                    # Speech detection via VAD (when triggered)
                    if len(self.audio_buffer) > self.SAMPLE_RATE // 4:
                        float_audio = np.array(self.audio_buffer[-self.SAMPLE_RATE//4:]).astype(np.float32) / 32768.0
                        
                        if self.is_speech(float_audio):
                            self.last_speech_time = datetime.now()
                        else:
                            silence = (datetime.now() - self.last_speech_time).total_seconds()
                            recording_duration = (datetime.now() - self.wake_time).total_seconds()
                            
                            # End recording if conditions met
                            if (silence > self.STOP_SILENCE_SEC and recording_duration > self.MIN_RECORDING_SEC and len(self.audio_buffer) > self.SAMPLE_RATE) or \
                               (recording_duration > self.MAX_RECORDING_SEC):
                                
                                logger.info(f"[{self.device_name}] Speech ended, processing...")
                                
                                # Log resampling stats if applicable
                                if self.needs_resampling:
                                    logger.info(
                                        f"[{self.device_name}] Resampled {self.stats['chunks_resampled']} chunks "
                                        f"during this recording"
                                    )
                                
                                # Process recording in background
                                await self.process_recording()
                                
                                # Reset state
                                self.triggered = False
                                self.audio_buffer = []
                                self.pre_buffer = []
                                self.wake_time = None
                                logger.info(f"[{self.device_name}] Ready for next wake word")
        
        except Exception as e:
            logger.error(f"[{self.device_name}] Error in audio processor: {e}")
        
        finally:
            self.running = False
            logger.info(f"[{self.device_name}] Audio processor stopped")
    
    async def process_recording(self):
        """Process the recorded audio (transcribe and send to webhook)."""
        import torch
        import torchaudio
        import os
        from datetime import datetime
        
        self.stats['recordings_processed'] += 1
        wav_filename = f"temp_{self.device_id}_{datetime.now().strftime('%Y%m%d_%H%M%S')}.wav"
        
        try:
            # Save audio
            full_audio = np.array(self.audio_buffer).astype(np.float32) / 32768.0
            torchaudio_tensor = torch.tensor(full_audio).unsqueeze(0)
            torchaudio.save(wav_filename, torchaudio_tensor, self.SAMPLE_RATE)
            
            # Transcribe (run in thread pool to not block)
            loop = asyncio.get_event_loop()
            segments, _ = await loop.run_in_executor(
                None,
                lambda: self.whisper_model.transcribe(wav_filename, beam_size=5)
            )
            
            transcript = " ".join([seg.text for seg in segments]).strip()
            
            if transcript:
                self.stats['transcriptions'] += 1
                logger.info(f"[{self.device_name}] Transcription: {transcript}")
                
                # Send to webhook with device info
                await self.webhook_handler(
                    device_id=self.device_id,
                    device_name=self.device_name,
                    text=transcript,
                    wav_file=wav_filename
                )
            else:
                logger.warning(f"[{self.device_name}] No transcript generated")
        
        except Exception as e:
            logger.error(f"[{self.device_name}] Error processing recording: {e}")
        
        finally:
            # Cleanup
            if os.path.exists(wav_filename):
                try:
                    os.remove(wav_filename)
                except:
                    pass
    
    async def start(self):
        """Start processing audio from this client."""
        await self.process_audio_stream()
    
    def stop(self):
        """Stop processing audio."""
        self.running = False


class AudioStreamManager:
    """
    Manages multiple concurrent audio stream processors.
    
    Each connected client gets its own processor that runs independently.
    """
    
    def __init__(self, server, models, webhook_handler, config):
        self.server = server
        self.models = models
        self.webhook_handler = webhook_handler
        self.config = config
        
        self.processors = {}  # client -> AudioStreamProcessor
        self.tasks = {}  # client -> asyncio.Task
        
        self.running = False
    
    async def monitor_clients(self):
        """Monitor for new/disconnected clients and manage processors."""
        logger.info("Audio stream manager started")
        self.running = True
        
        while self.running:
            try:
                current_clients = set(self.server.get_clients())
                existing_clients = set(self.processors.keys())
                
                # Start processors for new clients
                new_clients = current_clients - existing_clients
                for client in new_clients:
                    logger.info(f"Starting processor for {client.device_name}")
                    
                    processor = AudioStreamProcessor(
                        client=client,
                        porcupine=self.models['porcupine'],
                        vad_model=self.models['vad_model'],
                        vad_utils=self.models['vad_utils'],
                        whisper_model=self.models['whisper_model'],
                        encoder=self.models['encoder'],
                        webhook_handler=self.webhook_handler,
                        config=self.config,
                        websocket_server=self.server
                    )
                    
                    # Parse client metadata for sample rate information
                    if hasattr(client, 'handshake_data') and client.handshake_data:
                        processor.parse_client_metadata(client.handshake_data)
                    
                    self.processors[client] = processor
                    task = asyncio.create_task(processor.start())
                    self.tasks[client] = task
                
                # Clean up disconnected clients
                disconnected_clients = existing_clients - current_clients
                for client in disconnected_clients:
                    logger.info(f"Cleaning up processor for {client.device_name}")
                    
                    processor = self.processors.get(client)
                    if processor:
                        processor.stop()
                    
                    task = self.tasks.get(client)
                    if task:
                        task.cancel()
                    
                    self.processors.pop(client, None)
                    self.tasks.pop(client, None)
                
                # Log status
                if len(self.processors) > 0:
                    total_wake_words = sum(p.stats['wake_words_detected'] for p in self.processors.values())
                    total_transcriptions = sum(p.stats['transcriptions'] for p in self.processors.values())
                    logger.debug(
                        f"Active processors: {len(self.processors)}, "
                        f"Total wake words: {total_wake_words}, "
                        f"Total transcriptions: {total_transcriptions}"
                    )
                
                await asyncio.sleep(1)
            
            except Exception as e:
                logger.error(f"Error in client monitor: {e}")
                await asyncio.sleep(5)
        
        logger.info("Audio stream manager stopped")
    
    async def start(self):
        """Start the stream manager."""
        await self.monitor_clients()
    
    def stop(self):
        """Stop the stream manager and all processors."""
        self.running = False
        
        for processor in self.processors.values():
            processor.stop()
        
        for task in self.tasks.values():
            task.cancel()

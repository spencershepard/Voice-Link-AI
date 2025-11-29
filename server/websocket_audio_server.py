import asyncio

from dotenv import load_dotenv
import websockets
import numpy as np
import logging
from queue import Queue
from datetime import datetime
import json
import os
import sys
from pathlib import Path
import dotenv

load_dotenv()

# Add parent directory to path for support modules
parent_dir = Path(__file__).parent.parent
sys.path.insert(0, str(parent_dir))

from support.encryption import encrypt_data, decrypt_data, load_key_from_base64

# Get logger - logging is configured by server.py when imported as a module
logger = logging.getLogger(__name__)

# Load encryption key from environment
ENCRYPTION_KEY = None
ENCRYPTION_KEY_B64 = os.environ.get('ENCRYPTION_KEY')
REQUIRE_ENCRYPTION = os.environ.get('REQUIRE_ENCRYPTION', 'true').lower() in ('true', '1', 'yes')

# Print to console since logging may not be configured yet
if ENCRYPTION_KEY_B64:
    try:
        ENCRYPTION_KEY = load_key_from_base64(ENCRYPTION_KEY_B64)
        print(f"[websocket_audio_server] Encryption key loaded successfully")
    except Exception as e:
        print(f"[websocket_audio_server] ERROR loading encryption key: {e}")
        ENCRYPTION_KEY = None
else:
    print(f"[websocket_audio_server] No ENCRYPTION_KEY found in environment")


class AudioClient:
    """Represents a connected audio client (Raspberry Pi, ESP32, etc)."""
    
    def __init__(self, websocket, device_id=None, device_name=None, handshake_data=None):
        self.websocket = websocket
        self.device_id = device_id or str(id(websocket))
        self.device_name = device_name or f"Device-{self.device_id[:8]}"
        self.handshake_data = handshake_data  # Store raw handshake for metadata
        self.audio_queue = Queue(maxsize=100)
        self.connected = True
        self.decryption_error_logged = False  # Track if we've already logged a decryption error
        self.stats = {
            'chunks_received': 0,
            'bytes_received': 0,
            'connected_at': datetime.now()
        }
    
    def put_audio(self, audio_data):
        """Add audio data to this client's queue."""
        try:
            if self.audio_queue.full():
                # Drop oldest data if queue is full
                try:
                    self.audio_queue.get_nowait()
                except:
                    pass
            
            self.audio_queue.put(audio_data)
            self.stats['chunks_received'] += 1
            self.stats['bytes_received'] += len(audio_data)
            return True
        except Exception as e:
            logger.error(f"Error adding audio to queue for {self.device_name}: {e}")
            return False
    
    def get_audio(self, timeout=1.0):
        """Get audio data from this client's queue."""
        try:
            return self.audio_queue.get(timeout=timeout)
        except:
            return None
    
    def disconnect(self):
        """Mark client as disconnected."""
        self.connected = False


class WebSocketAudioServer:
    """
    WebSocket server that accepts multiple audio client connections.
    
    Each connected client streams audio independently, allowing
    multiple rooms/devices to work simultaneously.
    """
    
    def __init__(self, host='0.0.0.0', port=8765, samplerate=16000, blocksize=512):
        self.host = host
        self.port = port
        self.samplerate = samplerate
        self.blocksize = blocksize
        self.clients = {}  # websocket -> AudioClient
        self.server = None
        self.running = False
    
    async def handle_client(self, websocket):
        """Handle a connected audio client."""
        client_addr = websocket.remote_address
        logger.info(f"New client connection from {client_addr}")
        
        client = None
        
        try:
            # Receive handshake/config from client
            try:
                handshake_msg = await asyncio.wait_for(websocket.recv(), timeout=10.0)
                
                # Parse handshake (JSON format expected)
                try:
                    handshake = json.loads(handshake_msg)
                    device_id = handshake.get('device_id', str(id(websocket)))
                    device_name = handshake.get('device_name', f'Device-{client_addr[0]}')
                    
                    logger.info(f"Client handshake: {device_name} ({device_id})")
                    
                    # Send acknowledgment
                    ack = {
                        'status': 'connected',
                        'server_time': datetime.now().isoformat(),
                        'config': {
                            'samplerate': self.samplerate,
                            'blocksize': self.blocksize
                        }
                    }
                    await websocket.send(json.dumps(ack))
                    
                except json.JSONDecodeError:
                    # Legacy format - just use defaults
                    device_id = str(id(websocket))
                    device_name = f'Device-{client_addr[0]}'
                    logger.info(f"Client using legacy handshake format")
            
            except asyncio.TimeoutError:
                device_id = str(id(websocket))
                device_name = f'Device-{client_addr[0]}'
                logger.warning(f"No handshake received from {client_addr}, using defaults")
            
            # Create client object (store handshake_msg for metadata parsing)
            client = AudioClient(websocket, device_id, device_name, handshake_msg if 'handshake_msg' in locals() else None)
            self.clients[websocket] = client
            
            # Log encryption status for this client
            if ENCRYPTION_KEY:
                logger.info(f"🔐 {device_name} - Encryption ENABLED (will decrypt incoming audio)")
            else:
                logger.warning(f"⚠️ {device_name} - Encryption DISABLED (audio in plain text)")
            
            logger.info(f"{device_name} connected and ready (Total clients: {len(self.clients)})")
            
            # Receive audio chunks
            while self.running:
                try:
                    # Receive audio data
                    data = await asyncio.wait_for(websocket.recv(), timeout=30.0)
                    
                    # Check if it's binary audio data
                    if isinstance(data, bytes):
                        # Decrypt if encryption is enabled
                        if ENCRYPTION_KEY:
                            try:
                                decrypted_data = decrypt_data(data, ENCRYPTION_KEY)
                                client.put_audio(decrypted_data)
                                # Log first successful decryption
                                if client.stats['chunks_received'] == 1:
                                    logger.info(f"✅ {device_name} - First audio chunk decrypted successfully ({len(data)} -> {len(decrypted_data)} bytes)")
                                else:
                                    logger.debug(f"Decrypted audio from {device_name}: {len(data)} -> {len(decrypted_data)} bytes")
                            except Exception as e:
                                # Log the error only once to avoid log spam
                                if not client.decryption_error_logged:
                                    logger.error(f"Failed to decrypt audio from {device_name}: {e} (further errors will be suppressed)")
                                    client.decryption_error_logged = True
                                
                                # If encryption is required, disconnect client after decryption failure
                                if REQUIRE_ENCRYPTION:
                                    logger.error(f"REQUIRE_ENCRYPTION is enabled - disconnecting {device_name} due to decryption failure")
                                    break
                                
                                # Don't process undecryptable data, but keep connection alive
                                continue
                        else:
                            # Check if encryption is required
                            if REQUIRE_ENCRYPTION:
                                logger.error(f"REQUIRE_ENCRYPTION is enabled but {device_name} sent unencrypted data - disconnecting")
                                break
                            
                            # No encryption (backward compatibility)
                            if client.stats['chunks_received'] == 0:
                                logger.info(f"📭 {device_name} - Receiving UNENCRYPTED audio (backward compatibility mode)")
                            client.put_audio(data)
                    else:
                        # Could be a control message (heartbeat, etc)
                        logger.debug(f"Received non-audio message from {device_name}: {data[:100]}")
                
                except asyncio.TimeoutError:
                    # No data for 30 seconds, send ping
                    try:
                        pong = await websocket.ping()
                        await asyncio.wait_for(pong, timeout=5.0)
                    except:
                        logger.warning(f"{device_name} ping failed, disconnecting")
                        break
        
        except websockets.exceptions.ConnectionClosed:
            logger.info(f"{client.device_name if client else client_addr} disconnected normally")
        
        except Exception as e:
            logger.error(f"Error handling client {client.device_name if client else client_addr}: {e}")
        
        finally:
            # Clean up
            if client:
                client.disconnect()
                if websocket in self.clients:
                    del self.clients[websocket]
                
                duration = (datetime.now() - client.stats['connected_at']).total_seconds()
                logger.info(
                    f"{client.device_name} disconnected "
                    f"(Duration: {duration:.1f}s, Chunks: {client.stats['chunks_received']}, "
                    f"Total clients: {len(self.clients)})"
                )
    
    async def start(self):
        """Start the WebSocket server."""
        self.running = True
        
        logger.info("=" * 60)
        logger.info(f"Starting WebSocket Audio Server")
        logger.info(f"Listening on {self.host}:{self.port}")
        logger.info(f"Audio format: {self.samplerate}Hz, {self.blocksize} samples/chunk")
        logger.info("-" * 60)
        
        # Log encryption status
        if ENCRYPTION_KEY:
            logger.info("✅ ENCRYPTION: ENABLED")
            logger.info(f"   - Incoming audio will be DECRYPTED")
            logger.info(f"   - Outgoing audio will be ENCRYPTED")
            if REQUIRE_ENCRYPTION:
                logger.info("🔒 REQUIRE_ENCRYPTION: ENABLED (unencrypted clients will be rejected)")
        else:
            logger.warning("⚠️  ENCRYPTION: DISABLED")
            logger.warning("   - All audio will be transmitted in PLAIN TEXT")
            if REQUIRE_ENCRYPTION:
                logger.error("❌ REQUIRE_ENCRYPTION is ENABLED but no encryption key is loaded!")
                logger.error("   - All clients will be rejected!")
        
        logger.info("=" * 60)
        
        self.server = await websockets.serve(
            self.handle_client,
            self.host,
            self.port,
            ping_interval=20,
            ping_timeout=10
        )
        
        logger.info(f"Server ready! Waiting for client connections...")
    
    async def stop(self):
        """Stop the WebSocket server."""
        self.running = False
        
        # Close all client connections
        for websocket, client in list(self.clients.items()):
            try:
                await websocket.close()
            except:
                pass
        
        # Stop server
        if self.server:
            self.server.close()
            await self.server.wait_closed()
        
        logger.info("Server stopped")
    
    def get_clients(self):
        """Get list of connected clients."""
        return list(self.clients.values())
    
    def get_client_by_id(self, device_id):
        """Get a specific client by device ID."""
        for client in self.clients.values():
            if client.device_id == device_id:
                return client
        return None
    
    def get_client_count(self):
        """Get number of connected clients."""
        return len(self.clients)
    
    async def send_audio_to_client(self, device_id, audio_type, audio_data_b64):
        """
        Send audio response to a specific client.
        
        Args:
            device_id: Device ID of the client
            audio_type: 'audio_feedback' or 'audio_response'
            audio_data_b64: Base64 encoded audio data (will be encrypted if key available)
        """
        client = self.get_client_by_id(device_id)
        if not client:
            logger.warning(f"Client {device_id} not found, cannot send audio")
            return False
        
        try:
            import base64
            
            # Encrypt audio if encryption is enabled
            if ENCRYPTION_KEY:
                try:
                    # Decode from base64, encrypt, re-encode
                    audio_data = base64.b64decode(audio_data_b64)
                    encrypted_data = encrypt_data(audio_data, ENCRYPTION_KEY)
                    audio_data_b64 = base64.b64encode(encrypted_data).decode('utf-8')
                    logger.info(f"🔐 Encrypted {audio_type} for {client.device_name}: {len(audio_data)} -> {len(encrypted_data)} bytes")
                except Exception as e:
                    logger.error(f"Failed to encrypt audio for {client.device_name}: {e}")
                    return False
            else:
                logger.info(f"📤 Sending UNENCRYPTED {audio_type} to {client.device_name}")
            
            message = json.dumps({
                'type': audio_type,
                'audio': audio_data_b64,
                'timestamp': datetime.now().isoformat()
            })
            await client.websocket.send(message)
            logger.info(f"Sent {audio_type} to {client.device_name}")
            return True
        except Exception as e:
            logger.error(f"Error sending audio to {client.device_name}: {e}")
            return False
    
    async def send_audio_feedback(self, device_id, feedback_file_path):
        """
        Send audio feedback (wake/success/error sound) to client.
        
        Args:
            device_id: Device ID of the client
            feedback_file_path: Path to .wav file to send
        """
        try:
            import base64
            with open(feedback_file_path, 'rb') as f:
                audio_data = f.read()
            audio_b64 = base64.b64encode(audio_data).decode('utf-8')
            return await self.send_audio_to_client(device_id, 'audio_feedback', audio_b64)
        except Exception as e:
            logger.error(f"Error reading feedback file {feedback_file_path}: {e}")
            return False


async def main():
    """Example usage of WebSocket audio server."""
    server = WebSocketAudioServer(host='0.0.0.0', port=8765)
    
    try:
        await server.start()
        
        # Keep server running
        while True:
            await asyncio.sleep(1)
            
            # Log status every 30 seconds
            if int(datetime.now().timestamp()) % 30 == 0:
                logger.info(f"Server status: {server.get_client_count()} clients connected")
    
    except KeyboardInterrupt:
        logger.info("Shutting down server...")
    
    finally:
        await server.stop()


if __name__ == "__main__":
    # Configure logging when running standalone
    SCRIPT_DIR = os.path.dirname(os.path.abspath(__file__))
    LOG_FILE = os.path.join(SCRIPT_DIR, "voice_assistant.log")
    
    logging.basicConfig(
        level=logging.INFO,
        format='%(asctime)s - %(levelname)s - %(message)s',
        handlers=[
            logging.FileHandler(LOG_FILE, mode='a'),
            logging.StreamHandler()
        ]
    )
    
    asyncio.run(main())

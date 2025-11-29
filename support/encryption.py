"""
Simple AES-256-CBC encryption/decryption for audio data.

This module provides basic encryption utilities for securing audio streams
between client and server using a shared secret key.
"""

import os
import base64
import logging
from cryptography.hazmat.primitives.ciphers import Cipher, algorithms, modes
from cryptography.hazmat.backends import default_backend

logger = logging.getLogger(__name__)


def encrypt_data(data: bytes, key: bytes) -> bytes:
    """
    Encrypt data using AES-256-CBC.
    
    Args:
        data: Raw bytes to encrypt
        key: 32-byte encryption key
        
    Returns:
        Encrypted data with IV prepended (IV is first 16 bytes)
        
    Raises:
        ValueError: If key is not 32 bytes
    """
    if len(key) != 32:
        raise ValueError("Encryption key must be exactly 32 bytes for AES-256")
    
    # Generate random IV (16 bytes for AES)
    iv = os.urandom(16)
    
    # Create cipher
    cipher = Cipher(
        algorithms.AES(key),
        modes.CBC(iv),
        backend=default_backend()
    )
    
    # Pad data to be multiple of 16 bytes (PKCS7 padding)
    padding_length = 16 - (len(data) % 16)
    padded_data = data + bytes([padding_length] * padding_length)
    
    # Encrypt
    encryptor = cipher.encryptor()
    ciphertext = encryptor.update(padded_data) + encryptor.finalize()
    
    # Prepend IV to ciphertext
    return iv + ciphertext


def decrypt_data(encrypted_data: bytes, key: bytes) -> bytes:
    """
    Decrypt data using AES-256-CBC.
    
    Args:
        encrypted_data: Encrypted bytes with IV prepended
        key: 32-byte encryption key
        
    Returns:
        Decrypted data
        
    Raises:
        ValueError: If key is not 32 bytes or data is too short
        Exception: If decryption or padding validation fails
    """
    if len(key) != 32:
        raise ValueError("Encryption key must be exactly 32 bytes for AES-256")
    
    if len(encrypted_data) < 16:
        raise ValueError("Encrypted data is too short (must contain at least IV)")
    
    # Extract IV (first 16 bytes)
    iv = encrypted_data[:16]
    ciphertext = encrypted_data[16:]
    
    # Create cipher
    cipher = Cipher(
        algorithms.AES(key),
        modes.CBC(iv),
        backend=default_backend()
    )
    
    # Decrypt
    decryptor = cipher.decryptor()
    padded_data = decryptor.update(ciphertext) + decryptor.finalize()
    
    # Remove PKCS7 padding
    padding_length = padded_data[-1]
    
    # Validate padding
    if padding_length < 1 or padding_length > 16:
        raise ValueError("Invalid padding")
    
    for i in range(padding_length):
        if padded_data[-(i+1)] != padding_length:
            raise ValueError("Invalid padding")
    
    return padded_data[:-padding_length]


def load_key_from_base64(key_b64: str) -> bytes:
    """
    Load encryption key from base64 string.
    
    Args:
        key_b64: Base64-encoded key string
        
    Returns:
        32-byte key
        
    Raises:
        ValueError: If decoded key is not 32 bytes
    """
    key = base64.b64decode(key_b64)
    if len(key) != 32:
        raise ValueError(f"Decoded key must be 32 bytes, got {len(key)} bytes")
    return key


def generate_key() -> str:
    """
    Generate a random 32-byte key for AES-256.
    
    Returns:
        Base64-encoded key string suitable for .env file
    """
    key = os.urandom(32)
    return base64.b64encode(key).decode('utf-8')


if __name__ == "__main__":
    # Demo usage
    print("=" * 60)
    print("AES-256-CBC Encryption Demo")
    print("=" * 60)
    
    # Generate a key
    key_b64 = generate_key()
    print(f"\nGenerated key (base64): {key_b64}")
    print(f"Add this to your .env file as:")
    print(f"ENCRYPTION_KEY={key_b64}")
    
    # Test encryption/decryption
    key = load_key_from_base64(key_b64)
    test_data = b"Hello, this is test audio data!"
    
    print(f"\nOriginal data ({len(test_data)} bytes): {test_data}")
    
    encrypted = encrypt_data(test_data, key)
    print(f"Encrypted data ({len(encrypted)} bytes): {encrypted[:32]}...")
    
    decrypted = decrypt_data(encrypted, key)
    print(f"Decrypted data ({len(decrypted)} bytes): {decrypted}")
    
    assert test_data == decrypted, "Decryption failed!"
    print("\n✓ Encryption/decryption test passed!")

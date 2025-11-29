"""
Test script for AES encryption implementation.

Tests:
1. Key generation
2. Encryption/decryption round-trip
3. Different data sizes (simulating audio chunks)
4. Key mismatch detection
"""

import sys
from pathlib import Path

# Add parent directory to path
parent_dir = Path(__file__).parent.parent
sys.path.insert(0, str(parent_dir))

from support.encryption import (
    encrypt_data,
    decrypt_data,
    load_key_from_base64,
    generate_key
)

def test_basic_encryption():
    """Test basic encryption/decryption."""
    print("\n" + "="*60)
    print("Test 1: Basic Encryption/Decryption")
    print("="*60)
    
    # Generate a test key
    key_b64 = generate_key()
    key = load_key_from_base64(key_b64)
    print(f"✓ Generated key: {key_b64}")
    
    # Test data
    test_data = b"Hello, this is test audio data!"
    print(f"✓ Original data ({len(test_data)} bytes): {test_data}")
    
    # Encrypt
    encrypted = encrypt_data(test_data, key)
    print(f"✓ Encrypted data ({len(encrypted)} bytes): {encrypted[:32]}...")
    
    # Decrypt
    decrypted = decrypt_data(encrypted, key)
    print(f"✓ Decrypted data ({len(decrypted)} bytes): {decrypted}")
    
    # Verify
    assert test_data == decrypted, "Decryption failed!"
    print("✓ Test PASSED - data matches after round-trip")
    
    return True


def test_audio_chunk_sizes():
    """Test with realistic audio chunk sizes."""
    print("\n" + "="*60)
    print("Test 2: Audio Chunk Sizes")
    print("="*60)
    
    key_b64 = generate_key()
    key = load_key_from_base64(key_b64)
    
    # Typical audio chunk sizes (16-bit PCM samples)
    chunk_sizes = [
        512,   # 512 samples = 1024 bytes
        1024,  # 1024 samples = 2048 bytes
        2048,  # 2048 samples = 4096 bytes
    ]
    
    for samples in chunk_sizes:
        # Simulate 16-bit PCM audio (2 bytes per sample)
        chunk_bytes = samples * 2
        test_chunk = b'\x00\x01' * samples  # Alternating pattern
        
        encrypted = encrypt_data(test_chunk, key)
        decrypted = decrypt_data(encrypted, key)
        
        overhead = len(encrypted) - chunk_bytes
        overhead_pct = (overhead / chunk_bytes) * 100
        
        assert test_chunk == decrypted, f"Failed for {samples} samples"
        print(f"✓ {samples:4d} samples ({chunk_bytes:5d} bytes) -> {len(encrypted):5d} bytes encrypted (+{overhead_pct:.1f}% overhead)")
    
    print("✓ Test PASSED - all chunk sizes work correctly")
    return True


def test_key_mismatch():
    """Test that wrong key fails to decrypt."""
    print("\n" + "="*60)
    print("Test 3: Key Mismatch Detection")
    print("="*60)
    
    # Generate two different keys
    key1_b64 = generate_key()
    key2_b64 = generate_key()
    key1 = load_key_from_base64(key1_b64)
    key2 = load_key_from_base64(key2_b64)
    
    print(f"Key 1: {key1_b64}")
    print(f"Key 2: {key2_b64}")
    
    test_data = b"Secret audio data"
    
    # Encrypt with key1
    encrypted = encrypt_data(test_data, key1)
    print(f"✓ Encrypted with key1: {len(encrypted)} bytes")
    
    # Try to decrypt with key2 (should fail)
    try:
        decrypted = decrypt_data(encrypted, key2)
        # If we get here, the decryption succeeded (bad!)
        if decrypted != test_data:
            print("✓ Test PASSED - wrong key produced garbage data")
            return True
        else:
            print("✗ Test FAILED - wrong key somehow decrypted correctly!")
            return False
    except Exception as e:
        print(f"✓ Test PASSED - wrong key raised exception: {type(e).__name__}")
        return True


def test_empty_and_large_data():
    """Test edge cases: very small and large data."""
    print("\n" + "="*60)
    print("Test 4: Edge Cases (Small and Large Data)")
    print("="*60)
    
    key_b64 = generate_key()
    key = load_key_from_base64(key_b64)
    
    # Test very small data
    small_data = b"x"
    encrypted = encrypt_data(small_data, key)
    decrypted = decrypt_data(encrypted, key)
    assert small_data == decrypted
    print(f"✓ Small data (1 byte) -> {len(encrypted)} bytes encrypted")
    
    # Test large data (simulating 1 second of 16kHz 16-bit audio)
    large_data = b'\x00\x01' * 16000  # 32000 bytes
    encrypted = encrypt_data(large_data, key)
    decrypted = decrypt_data(encrypted, key)
    assert large_data == decrypted
    overhead = len(encrypted) - len(large_data)
    print(f"✓ Large data ({len(large_data)} bytes) -> {len(encrypted)} bytes encrypted (+{overhead} bytes)")
    
    print("✓ Test PASSED - edge cases handled correctly")
    return True


def main():
    """Run all tests."""
    print("\n" + "="*60)
    print("AES-256 Encryption Test Suite")
    print("="*60)
    
    tests = [
        test_basic_encryption,
        test_audio_chunk_sizes,
        test_key_mismatch,
        test_empty_and_large_data,
    ]
    
    passed = 0
    failed = 0
    
    for test_func in tests:
        try:
            if test_func():
                passed += 1
            else:
                failed += 1
        except Exception as e:
            print(f"✗ Test FAILED with exception: {e}")
            import traceback
            traceback.print_exc()
            failed += 1
    
    # Summary
    print("\n" + "="*60)
    print(f"Test Results: {passed} passed, {failed} failed")
    print("="*60)
    
    if failed == 0:
        print("✓ All tests PASSED!")
        return 0
    else:
        print("✗ Some tests FAILED")
        return 1


if __name__ == "__main__":
    sys.exit(main())

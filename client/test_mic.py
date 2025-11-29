import sounddevice as sd
import numpy as np
import sys
import os
from pathlib import Path
from dotenv import load_dotenv

load_dotenv()

parent_dir = Path(__file__).parent.parent
sys.path.insert(0, str(parent_dir))

from support.audio_device import resolve_audio_device

# Get device and gain from .env
device_name = os.getenv('INPUT_AUDIO_DEVICE_NAME')
mic_gain = float(os.getenv('MIC_GAIN', '1.0'))
print(f"Looking for: {device_name}")
print(f"Microphone gain: {mic_gain}x")

device_index = resolve_audio_device(device_name, device_type='input')
if device_index is None:
    print("Using default device")
else:
    device_info = sd.query_devices(device_index, 'input')
    print(f"Using device [{device_index}]: {device_info['name']}")
    print(f"Sample rate: {device_info['default_samplerate']} Hz")
    print(f"Channels: {device_info['max_input_channels']}")

print("\n" + "="*60)
print("Recording for 3 seconds... Make some noise!")
print("="*60 + "\n")

# Record 3 seconds
duration = 3
samplerate = 44100

recording = sd.rec(
    int(duration * samplerate),
    samplerate=samplerate,
    channels=1,
    dtype=np.float32,
    device=device_index
)
sd.wait()

# Apply gain
recording = recording * mic_gain

# Check if we got audio
audio_level = np.abs(recording).mean()
max_level = np.abs(recording).max()

print(f"Average audio level: {audio_level:.6f}")
print(f"Max audio level: {max_level:.6f}")

# Analyze and provide recommendations
print("\n" + "="*60)
print("ANALYSIS & RECOMMENDATIONS")
print("="*60)

if audio_level < 0.001:
    print("\n⚠️  WARNING: Audio level very low - microphone might not be working!")
elif max_level > 0.95:
    print("\n⚠️  WARNING: Audio is clipping (too loud)!")
    # Calculate recommended gain reduction
    if mic_gain > 0:
        recommended_gain = (0.8 / max_level) * mic_gain
        print(f"   Current gain: {mic_gain}x")
        print(f"   Recommended gain: {recommended_gain:.2f}x")
        print(f"   Add to .env: MIC_GAIN={recommended_gain:.2f}")
    else:
        print("   Reduce MIC_GAIN in your .env file")
elif max_level < 0.1:
    print("\n📢 Audio level is very low")
    # Calculate recommended gain increase
    recommended_gain = (0.5 / max_level) * mic_gain if max_level > 0 else mic_gain * 2
    # Cap recommendation at reasonable level
    recommended_gain = min(recommended_gain, mic_gain * 3)
    print(f"   Current gain: {mic_gain}x")
    print(f"   Recommended gain: {recommended_gain:.2f}x")
    print(f"   Add to .env: MIC_GAIN={recommended_gain:.2f}")
elif max_level < 0.3:
    print("\n🔉 Audio level is low")
    recommended_gain = (0.5 / max_level) * mic_gain if max_level > 0 else mic_gain * 1.5
    recommended_gain = min(recommended_gain, mic_gain * 2)
    print(f"   Current gain: {mic_gain}x")
    print(f"   Recommended gain: {recommended_gain:.2f}x")
    print(f"   Add to .env: MIC_GAIN={recommended_gain:.2f}")
elif max_level > 0.8:
    print("\n🔊 Audio level is high (close to clipping)")
    recommended_gain = (0.7 / max_level) * mic_gain
    print(f"   Current gain: {mic_gain}x")
    print(f"   Recommended gain: {recommended_gain:.2f}x")
    print(f"   Add to .env: MIC_GAIN={recommended_gain:.2f}")
else:
    print("\n✓ Audio levels look good!")
    print(f"   Target range: 0.3 - 0.8 (you're at {max_level:.2f})")
    print(f"   Current gain: {mic_gain}x")

# Optional: Play it back
try:
    print("\n" + "="*60)
    print("Playing back recording...")
    print("="*60)
    sd.play(recording, samplerate)
    sd.wait()
except Exception as e:
    print(f"Playback error: {e}")
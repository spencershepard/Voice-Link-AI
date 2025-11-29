"""
Audio device management utilities for sounddevice.

Provides functions to resolve audio devices by name and query device information.
"""

import sounddevice as sd
from typing import Optional, List, Tuple


def resolve_audio_device(device_name: Optional[str], device_type: str = 'input') -> Optional[int]:
    """
    Resolve audio device from name or return None for default device.
    
    Performs case-insensitive partial matching on device names. If multiple devices
    match, uses the first match. If no match is found, returns None for default device.
    
    Args:
        device_name: Device name string or None for default device
        device_type: 'input' or 'output'
    
    Returns:
        Device index (int) or None for default device
    
    Examples:
        >>> resolve_audio_device("Brio 101", "input")
        1
        >>> resolve_audio_device(None, "input")
        None
    """
    if device_name is None or device_name == '' or device_name.lower() == 'none':
        return None
    
    # Search for device by name (case-insensitive partial match)
    devices = sd.query_devices()
    matches = []
    
    for idx, device in enumerate(devices):
        # Skip devices that don't support the required type
        if device_type == 'input' and device['max_input_channels'] == 0:
            continue
        if device_type == 'output' and device['max_output_channels'] == 0:
            continue
        
        device_name_lower = device['name'].lower()
        search_name_lower = device_name.lower()
        
        # Exact match (highest priority)
        if device_name_lower == search_name_lower:
            return idx
        
        # Partial match
        if search_name_lower in device_name_lower:
            matches.append((idx, device['name']))
    
    if len(matches) == 1:
        print(f"Found {device_type} device: {matches[0][1]} (index {matches[0][0]})")
        return matches[0][0]
    elif len(matches) > 1:
        print(f"Multiple devices found matching '{device_name}':")
        for idx, name in matches:
            print(f"  - Device {idx}: {name}")
        print(f"Using first match: {matches[0][1]} (index {matches[0][0]})")
        return matches[0][0]
    else:
        print(f"No {device_type} device found matching '{device_name}', using default device")
        return None


def get_audio_devices(device_type: Optional[str] = None) -> List[Tuple[int, str, dict]]:
    """
    Get list of available audio devices.
    
    Args:
        device_type: Filter by 'input', 'output', or None for all devices
    
    Returns:
        List of tuples: (index, name, device_info)
    """
    devices = sd.query_devices()
    result = []
    
    for idx, device in enumerate(devices):
        if device_type == 'input' and device['max_input_channels'] == 0:
            continue
        if device_type == 'output' and device['max_output_channels'] == 0:
            continue
        
        result.append((idx, device['name'], device))
    
    return result


def print_device_info(device_index: Optional[int], device_type: str = 'input') -> None:
    """
    Print information about a specific audio device.
    
    Args:
        device_index: Device index or None for default device
        device_type: 'input' or 'output' (for display purposes)
    """
    if device_index is not None:
        device_info = sd.query_devices(device_index)
        print(f"Using {device_type} device: {device_info['name']} (index {device_index})")
    else:
        print(f"Using default {device_type} device")


def list_all_devices(device_type: Optional[str] = None) -> None:
    """
    Print a formatted list of all available audio devices.
    
    Args:
        device_type: Filter by 'input', 'output', or None for all devices
    """
    print("Available Audio Devices:")
    print("=" * 80)
    
    devices = get_audio_devices(device_type)
    
    for idx, name, info in devices:
        device_type_str = []
        if info['max_input_channels'] > 0:
            device_type_str.append(f"INPUT ({info['max_input_channels']}ch)")
        if info['max_output_channels'] > 0:
            device_type_str.append(f"OUTPUT ({info['max_output_channels']}ch)")
        
        type_display = " | ".join(device_type_str)
        
        print(f"\nDevice {idx}: {name}")
        print(f"  Type: {type_display}")
        print(f"  Sample Rate: {info['default_samplerate']} Hz")
        print(f"  Host API: {sd.query_hostapis(info['hostapi'])['name']}")

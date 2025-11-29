# Voice Assistant Client
Multiple clients can connect to a single Voice Assistant server. This light-weight client application uses WebSockets to stream audio data to the server and receive responses.  It is suitable for deployment on devices like Raspberry Pi, desktops, or any system with microphone and speaker capabilities.


## Installation
1. Clone this repository.
2. Create and activate a virtual environment (optional but recommended):
   ```bash
   cd client
   python -m venv .venv
   source .venv/bin/activate  # On Windows use `venv\Scripts\activate`
   ```
3. Install the required dependencies:
   ```bash
   cd client
   pip install -r requirements.txt
   ```
    **Troubleshooting:** If you encounter issues installing `numpy` on a Raspberry Pi, try installing it via apt:
    ```bash
    sudo apt-get install python3-numpy
    ```
    Then, re-create your virtual environment with the `--system-site-packages` option, before installing the other dependencies.
4.  Configure .env file:
    Create a `.env` file in the `client` directory based on the provided `.env.example` file. Update the settings as needed, particularly the `SERVER_URL` to point to your Voice Assistant server.

## Service Installation (optional)
To install the Voice Assistant Client as a systemd service on Linux:

Run install_service.sh with appropriate arguments:

```bash
sudo ./install_service.sh --venv-path /path/to/venv --client-path /path/to/client --device-id your-device-id --device-name "Your Device Name"
```

### Troubleshooting

#### Service fails to start

1. **Check service status:**
   ```bash
   sudo systemctl status voice-assistant-client
   ```

2. **Check logs for errors:**
   ```bash
   sudo journalctl -u voice-assistant-client -n 50
   ```

3. **Common issues:**
   - Virtual environment path is incorrect
   - Python dependencies not installed
   - Missing `.env` file
   - WebSocket server is not running
   - Audio device permissions

### Permission Issues

If the service can't access audio devices:

1. Add the service user to the `audio` group:
   ```bash
   sudo usermod -aG audio your-username
   ```

2. Restart the service:
   ```bash
   sudo systemctl restart voice-assistant-client
   ```
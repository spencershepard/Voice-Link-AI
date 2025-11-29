# Voice Assistant Server
This is the server component of the Voice Assistant application. It handles hotword detection, voice recognition, speech-to-text processing, and response generation.  

It's recommended to run this server on a machine with a GPU for optimal performance.

## Installation

1. Create and activate a virtual environment:
   ```powershell
   python -m venv .venv
   .\.venv\Scripts\Activate.ps1 
   ```

2. Install dependencies:
```powershell
# Install PyTorch
pip install torch torchvision torchaudio --index-url https://download.pytorch.org/whl/cu129

# Install other dependencies
pip install -r requirements.txt
```
3. Configure environment variables:
   - Copy the `.env.example` file to `.env` and set the required environment variables.

4. Run the server:
   ```powershell
   python server.py
   ```
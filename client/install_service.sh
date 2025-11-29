#!/bin/bash

# Voice Assistant Client - Service Installation Script
# This script installs the voice client as a systemd service
# Note: This script can be run again to reinstall with different parameters

set -e  # Exit on error

# Get the directory where this script is located
SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"

# Get the username from command line argument, default to root if not provided
CURRENT_USER="${1:-root}"

echo "Installing Voice Assistant Client Service..."
echo "Script directory: $SCRIPT_DIR"
echo "User: $CURRENT_USER"
echo ""
echo "Usage: sudo ./install_service.sh [username]"
echo "  If no username is provided, defaults to 'root'"
echo ""

# Check if running as root
if [ "$EUID" -ne 0 ]; then 
    echo "Please run this script with sudo"
    exit 1
fi

# Check if the service file exists
SERVICE_TEMPLATE="$SCRIPT_DIR/voice-client.service"
if [ ! -f "$SERVICE_TEMPLATE" ]; then
    echo "Error: Service template file not found at $SERVICE_TEMPLATE"
    exit 1
fi

# Create a temporary file with substituted values
TEMP_SERVICE=$(mktemp)
sed -e "s|%USER%|$CURRENT_USER|g" \
    -e "s|%INSTALL_DIR%|$SCRIPT_DIR|g" \
    "$SERVICE_TEMPLATE" > "$TEMP_SERVICE"

# Copy the service file to systemd directory
SERVICE_DEST="/etc/systemd/system/voice-client.service"
cp "$TEMP_SERVICE" "$SERVICE_DEST"
rm "$TEMP_SERVICE"

echo "Service file installed to $SERVICE_DEST"

# Set proper permissions
chmod 644 "$SERVICE_DEST"

# Reload systemd daemon
systemctl daemon-reload

echo ""
echo "Service installed successfully!"
echo ""
echo "To enable the service to start on boot:"
echo "  sudo systemctl enable voice-client.service"
echo ""
echo "To start the service now:"
echo "  sudo systemctl start voice-client.service"
echo ""
echo "To check service status:"
echo "  sudo systemctl status voice-client.service"
echo ""
echo "To view service logs:"
echo "  sudo journalctl -u voice-client.service -f"

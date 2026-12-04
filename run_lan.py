"""Start Parsonix Client Hub for access from devices on the same private Wi-Fi/LAN."""
import os
import socket
from app import app


def get_lan_ip():
    """Discover the preferred private LAN IPv4 without sending application data."""
    sock = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
    try:
        # UDP connect selects the outgoing interface; it does not send a packet.
        sock.connect(("192.0.2.1", 80))
        return sock.getsockname()[0]
    except OSError:
        return "YOUR-COMPUTER-LAN-IP"
    finally:
        sock.close()


if __name__ == "__main__":
    host = os.environ.get("HOST", "0.0.0.0")
    port = int(os.environ.get("PORT", "5000"))
    lan_ip = get_lan_ip()
    print()
    print("=" * 64)
    print("PARSONIX CLIENT HUB - LOCAL NETWORK ACCESS")
    print("=" * 64)
    print(f"On this computer:  http://127.0.0.1:{port}/login")
    print(f"On same Wi-Fi:     http://{lan_ip}:{port}/login")
    print()
    print("Keep this window open while other devices use the application.")
    print("Press CTRL+C to stop the server.")
    print("=" * 64)
    app.run(host=host, port=port, debug=False, use_reloader=False)

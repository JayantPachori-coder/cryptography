import subprocess
import time
import sys
import os

# Ensure you are inside the project folder
project_path = os.path.dirname(os.path.abspath(__file__))

# Paths to server and simulator
server_file = os.path.join(project_path, "server.py")
simulate_file = os.path.join(project_path, "simulate.py")

print("🚀 Starting Secure Environment Dashboard...\n")

# Start Flask server on localhost with debug mode
print("▶ Starting server.py on localhost with debug mode ...")
server_process = subprocess.Popen([sys.executable, server_file, "--host", "127.0.0.1", "--debug"])

# Wait for server to start properly
print("⏳ Waiting for server to initialize...")
time.sleep(5)

# Start simulator
print("▶ Starting simulate.py ...")
simulate_process = subprocess.Popen([sys.executable, simulate_file])

print("\n✅ Both server.py and simulate.py are now running!")
print("🌐 Open your browser at: http://127.0.0.1:5000/\n")

print("Press CTRL + C to stop both processes...\n")

try:
    server_process.wait()
    simulate_process.wait()
except KeyboardInterrupt:
    print("\n🛑 Stopping all processes...")
    server_process.terminate()
    simulate_process.terminate()
    print("✔ All stopped successfully.")


import socket
import threading
import json
import time
import uuid

from Events import CRICKET_EVENTS

HOST = "127.0.0.1"   
PORT = 9999          
EVENT_DELAY = 2.0    


USER_SESSIONS = {}
LOCK = threading.Lock()

VALID_FILTERS = {"wicket", "six", "four", "other"}

def send_message(client_socket, data: dict):
    """Serialize data to JSON and send as a newline-terminated string."""
    try:
        message = json.dumps(data) + "\n"
        client_socket.sendall(message.encode("utf-8"))
    except (BrokenPipeError, OSError):
        pass

def passes_filter(event: dict, filters: set) -> bool:
    """
    Returns True if the event type is in the user's active filter set.
    An empty filter set means nothing is shown (user has toggled everything off).
    """
    if not filters:
        return False
    return event["type"] in filters

def handle_client_messages(user_id: str, client_socket: socket.socket):
    """
    Runs in its own thread per client.
    Reads messages from the client (e.g., toggle requests) and updates
    that user's filter set in USER_SESSIONS.
    """
    buffer = ""
    while True:
        try:
            chunk = client_socket.recv(1024).decode("utf-8")
            if not chunk:
                break

            buffer += chunk
            while "\n" in buffer:
                line, buffer = buffer.split("\n", 1)
                line = line.strip()
                if not line:
                    continue

                try:
                    msg = json.loads(line)
                except json.JSONDecodeError:
                    send_message(client_socket, {
                        "type": "error",
                        "text": "Invalid JSON received by server."
                    })
                    continue

                action = msg.get("action")

                if action == "toggle":
                    filter_name = msg.get("filter", "").lower()
                    if filter_name not in VALID_FILTERS:
                        send_message(client_socket, {
                            "type": "error",
                            "text": f"Unknown filter: '{filter_name}'. "
                                    f"Valid options: {sorted(VALID_FILTERS)}"
                        })
                        continue

                    with LOCK:
                        current_filters = USER_SESSIONS[user_id]["filters"]
                        if filter_name in current_filters:
                            current_filters.remove(filter_name)
                            action_word = "disabled"
                        else:
                            current_filters.add(filter_name)
                            action_word = "enabled"

                    send_message(client_socket, {
                        "type": "info",
                        "text": f"Filter '{filter_name}' {action_word}. "
                                f"Active: {sorted(current_filters)}"
                    })

                elif action == "status":
                    with LOCK:
                        active = sorted(USER_SESSIONS[user_id]["filters"])
                    send_message(client_socket, {
                        "type": "info",
                        "text": f"Your active filters: {active}"
                    })

                else:
                    send_message(client_socket, {
                        "type": "error",
                        "text": f"Unknown action: '{action}'. "
                                "Use 'toggle' or 'status'."
                    })

        except (ConnectionResetError, OSError):
            break

    with LOCK:
        if user_id in USER_SESSIONS:
            del USER_SESSIONS[user_id]
    print(f"[Server] User {user_id[:8]} disconnected. "
          f"Active sessions: {len(USER_SESSIONS)}")

def broadcast_events():
    """
    Runs in its own thread.
    Iterates through CRICKET_EVENTS, pausing EVENT_DELAY seconds between each.
    For each event, checks every connected user's filter and sends only
    if the event type matches that user's active filters.
    """
    time.sleep(2)  
    print(f"[Server] Starting event broadcast ({len(CRICKET_EVENTS)} events)...")

    for event in CRICKET_EVENTS:
        time.sleep(EVENT_DELAY)

        with LOCK:
            sessions_snapshot = dict(USER_SESSIONS)

        if not sessions_snapshot:
            print("[Server] No clients connected; waiting...")
            continue

        for user_id, session in sessions_snapshot.items():
            if passes_filter(event, session["filters"]):
                send_message(session["socket"], {
                    "type": "event",
                    "event_type": event["type"],
                    "player":     event["player"],
                    "over":       event["over"],
                    "description": event["description"],
                })

    print("[Server] All events broadcast. Sending match-end signal.")
    with LOCK:
        sessions_snapshot = dict(USER_SESSIONS)

    for user_id, session in sessions_snapshot.items():
        send_message(session["socket"], {
            "type": "match_end",
            "text": "Match has ended. No more events."
        })

def accept_connections(server_socket: socket.socket):
    """
    Runs in the main thread.
    Accepts new TCP connections and registers each as a new user session.
    Spawns a dedicated message-handling thread per client.
    """
    print(f"[Server] Listening on {HOST}:{PORT}. Waiting for clients...")
    while True:
        try:
            client_socket, address = server_socket.accept()
        except OSError:
            break  
        user_id = str(uuid.uuid4())  

        with LOCK:
            USER_SESSIONS[user_id] = {
                "filters": {"wicket", "six", "four"},  
                "socket":  client_socket,
            }

        print(f"[Server] New client from {address}. "
              f"User ID: {user_id[:8]}... "
              f"Active sessions: {len(USER_SESSIONS)}")

        send_message(client_socket, {
            "type": "welcome",
            "user_id": user_id,
            "text": "Connected to Cricket Highlights Server!",
            "default_filters": ["wicket", "six", "four"],
            "help": (
                "Commands: 't wicket' | 't six' | 't four' | 't other' | 'status' | 'quit'"
            )
        })

        msg_thread = threading.Thread(
            target=handle_client_messages,
            args=(user_id, client_socket),
            daemon=True  
        )
        msg_thread.start()

if __name__ == "__main__":
    server_socket = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
    server_socket.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
    server_socket.bind((HOST, PORT))
    server_socket.listen(50)  

    broadcast_thread = threading.Thread(target=broadcast_events, daemon=True)
    broadcast_thread.start()

    try:
        accept_connections(server_socket)
    except KeyboardInterrupt:
        print("\n[Server] Shutting down.")
    finally:
        server_socket.close()

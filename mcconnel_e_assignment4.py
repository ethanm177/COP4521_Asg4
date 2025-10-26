from socket import *
import sys
import threading
import json
import os
import time

GOODBYEMSGFILE = "./goodbye.txt"
BEFORELOGINMSGFILE = "./prelogin.txt"
ACCOUNTS_FILE = "./accounts.json"

beforeLoginMsg = ''
goodbyeMsg = ''

lock = threading.RLock()
clients = {}    
users_online = {}     
rooms = {}            
next_room_id = 1

def loadMsgs():
    global beforeLoginMsg, goodbyeMsg
    try:
        if os.path.exists(BEFORELOGINMSGFILE):
            with open(BEFORELOGINMSGFILE, "r", encoding="utf-8") as f:
                beforeLoginMsg = f.read().rstrip("\n")
        else:
            beforeLoginMsg = ""
    except Exception:
        beforeLoginMsg = ""
    try:
        if os.path.exists(GOODBYEMSGFILE):
            with open(GOODBYEMSGFILE, "r", encoding="utf-8") as f:
                goodbyeMsg = f.read().rstrip("\n")
        else:
            goodbyeMsg = "Have a fantastic day!"
    except Exception:
        goodbyeMsg = "Have a fantastic day!"

def load_accounts():
    if not os.path.exists(ACCOUNTS_FILE):
        return {}
    try:
        with open(ACCOUNTS_FILE, "r", encoding="utf-8") as f:
            return json.load(f)
    except Exception:
        return {}

def save_accounts(accounts):
    tmp = ACCOUNTS_FILE + ".tmp"
    with open(tmp, "w", encoding="utf-8") as f:
        json.dump(accounts, f, indent=2)
    os.replace(tmp, ACCOUNTS_FILE)

accounts = load_accounts()

def send(sock, text):
    try:
        sock.sendall((text + "\r\n").encode("utf-8", errors="ignore"))
    except Exception:
        pass

def current_username(sock):
    info = clients.get(sock)
    if info:
        return info.get("username")
    return None

def safe_remove_client(sock):
    global rooms
    with lock:
        info = clients.pop(sock, None)
        if not info:
            try:
                sock.close()
            except:
                pass
            return
        username = info.get("username")
        if username and username in users_online:
            users_online.pop(username, None)
        to_close = []
        #kick user from room
        for rid, rinfo in list(rooms.items()):
            if username in rinfo['members']:
                rinfo['members'].discard(username)
                # notify other members
                for member in list(rinfo['members']):
                    msock = users_online.get(member)
                    if msock:
                        send(msock, f"[System] {username} left room {rid}.")
                if rinfo['leader'] == username:
                    to_close.append(rid)
        for rid in to_close:
            rinfo = rooms.pop(rid, None)
            if rinfo:
                for member in rinfo['members']:
                    msock = users_online.get(member)
                    if msock:
                        send(msock, f"[System] Room {rid} ('{rinfo['topic']}') closed (leader left).")
        try:
            sock.close()
        except:
            pass

def broadcast(message, sender=None):
    with lock:
        for uname, sock in list(users_online.items()):
            if sender:
                acct = accounts.get(uname, {})
                blocked = acct.get("blocked", [])
                if sender in blocked:
                    continue
                clientinfo = None
                for s, info in clients.items():
                    if info.get('username') == uname:
                        clientinfo = info
                        break
                if clientinfo:
                    if sender in clientinfo.get("blocked_session", set()):
                        continue
            if sender:
                send(sock, f"[Broadcast] {sender}: {message}")
            else:
                send(sock, f"[Broadcast]: {message}")

def send_to_user(target, message, sender=None):
    with lock:
        sock = users_online.get(target)
        if not sock:
            return False
        if sender:
            acct = accounts.get(target, {})
            if sender in acct.get("blocked", []):
                return False
            # session-only block for guests
            clientinfo = None
            for s, info in clients.items():
                if info.get('username') == target:
                    clientinfo = info
                    break
            if clientinfo and sender in clientinfo.get("blocked_session", set()):
                return False
        if sender:
            send(sock, f"[From {sender}] {message}")
        else:
            send(sock, message)
        return True

def handle_register(sock, args):
    if len(args) != 2:
        send(sock, "Usage: register <username> <password>")
        return
    username, passwd = args
    with lock:
        if username in accounts:
            send(sock, "Error: username already exists.")
            return
        accounts[username] = {"passwd": passwd, "info": "", "blocked": []}
        save_accounts(accounts)
    send(sock, f"User '{username}' has been registered. Use 'login {username} <passwd>' to login.")

def handle_login(sock, args):
    if len(args) != 2:
        send(sock, "Usage: login <username> <password>")
        return
    username, passwd = args
    with lock:
        acct = accounts.get(username)
        if not acct or acct.get("passwd") != passwd:
            send(sock, "Login error: Incorrect username or password.")
            return
        if username in users_online:
            send(sock, "User is already online.")
            return
        clients[sock]['username'] = username
        users_online[username] = sock
    send(sock, f"Welcome, {username}!")

def handle_guest(sock, args):
    with lock:
        i = 1
        while True:
            g = f"guest{i}"
            if g not in users_online and g not in accounts:
                break
            i += 1
        clients[sock]['username'] = g
        users_online[g] = sock
    send(sock, f"Logged in as {g}. Use 'register <user> <passwd>' to create an account.")

def handle_who(sock, args):
    with lock:
        send(sock, "Online users:")
        for u in sorted(users_online.keys()):
            send(sock, f" - {u}")

def handle_status(sock, args):
    if len(args) > 1:
        send(sock, "Usage: status [username]")
        return
    target = args[0] if args else current_username(sock)
    if not target:
        send(sock, "You are not logged in.")
        return
    with lock:
        acct = accounts.get(target)
        info_text = acct.get("info", "") if acct else ""
        online = "online" if target in users_online else "offline"
        send(sock, f"User: {target} ({online})")
        send(sock, f"Info: {info_text}")
        blocked = acct.get("blocked", []) if acct else []
        send(sock, f"Blocked: {', '.join(blocked) if blocked else '(none)'}")

def handle_info(sock, args):
    username = current_username(sock)
    if not username:
        send(sock, "You must be logged in (or as guest).")
        return
    with lock:
        if args:
            text = " ".join(args)
            if username in accounts:
                accounts[username]['info'] = text
                save_accounts(accounts)
            else:
                clients[sock]['info'] = text
            send(sock, "Info updated.")
        else:
            acct = accounts.get(username)
            text = acct.get("info", "") if acct else clients[sock].get("info", "")
            send(sock, f"Info: {text}")

def handle_help(sock, args):
    help_lines = [
        "who",
        "status [user]",
        "start <topic>",
        "rooms",
        "join <room number>",
        "leave <room number>",
        "shout <message>",
        "tell <user><message>",
        "info [Info_text]",
        "quit",
        "exit",
        "block <user>",
        "unblock <user>",
        "say <room number><msg>",
        "help",
        "register <user><passwd>"
    ]
    for l in help_lines:
        send(sock, l)

def handle_start(sock, args):
    global next_room_id
    username = current_username(sock)
    if not username:
        send(sock, "Login to use a room.")
        return
    if not args:
        send(sock, "Usage: start <topic>")
        return
    topic = " ".join(args)
    with lock:
        rid = next_room_id
        next_room_id += 1
        rooms[rid] = {"topic": topic, "leader": username, "members": set([username])}
    send(sock, f"Room {rid} started for topic: {topic}. You are the leader.")
    # notify others
    with lock:
        for u, s in users_online.items():
            if u != username:
                send(s, f"[System] New room {rid} started: '{topic}' by {username}")

def handle_rooms(sock, args):
    with lock:
        if not rooms:
            send(sock, "No current rooms.")
            return
        for rid, rinfo in sorted(rooms.items()):
            send(sock, f"{rid}: '{rinfo['topic']}' leader={rinfo['leader']} members={len(rinfo['members'])}")

def handle_join(sock, args):
    if len(args) != 1:
        send(sock, "Usage: join <room#>")
        return
    username = current_username(sock)
    if not username:
        send(sock, "Login or use guest to join a room.")
        return
    try:
        rid = int(args[0])
    except:
        send(sock, "Invalid room number.")
        return
    with lock:
        rinfo = rooms.get(rid)
        if not rinfo:
            send(sock, "Room does not exist.")
            return
        rinfo['members'].add(username)
    send(sock, f"You joined room {rid} ('{rinfo['topic']}').")
    # notify room
    for member in list(rinfo['members']):
        if member != username:
            msock = users_online.get(member)
            if msock:
                send(msock, f"[Room {rid}] {username} joined the room.")

def handle_leave(sock, args):
    if len(args) != 1:
        send(sock, "Usage: leave <room#>")
        return
    username = current_username(sock)
    if not username:
        send(sock, "Login or use guest to leave a room.")
        return
    try:
        rid = int(args[0])
    except:
        send(sock, "Invalid room number.")
        return
    with lock:
        rinfo = rooms.get(rid)
        if not rinfo:
            send(sock, "Room does not exist.")
            return
        if username not in rinfo['members']:
            send(sock, "You are not a member of that room.")
            return
        rinfo['members'].discard(username)
        if rinfo['leader'] == username:
            members = list(rinfo['members'])
            rooms.pop(rid, None)
            for member in members:
                msock = users_online.get(member)
                if msock:
                    send(msock, f"[System] Room {rid} ('{rinfo['topic']}') closed (leader left).")
            send(sock, f"You left and closed room {rid}.")
        else:
            for member in list(rinfo['members']):
                msock = users_online.get(member)
                if msock:
                    send(msock, f"[Room {rid}] {username} left the room.")
            send(sock, f"You left room {rid} ('{rinfo['topic']}').")

def handle_shout(sock, args):
    if not args:
        send(sock, "Usage: shout <message>")
        return
    username = current_username(sock)
    msg = " ".join(args)
    broadcast(msg, sender=username)
    send(sock, "Shout sent.")

def handle_tell(sock, args):
    if len(args) < 2:
        send(sock, "Usage: tell <user> <message>")
        return
    username = current_username(sock)
    if not username:
        send(sock, "You must be logged in (or guest) to tell someone something.")
        return
    target = args[0]
    msg = " ".join(args[1:])
    with lock:
        if target not in accounts and target not in users_online:
            send(sock, "User does not exist.")
            return
        if target not in users_online:
            send(sock, "User is not online.")
            return
    # send respecting blocks
    ok = send_to_user(target, msg, sender=username)
    if ok:
        send(sock, f"Message sent to {target}.")
    else:
        send(sock, f"Message could not be delivered to {target} (they may have blocked you).")

def handle_block(sock, args):
    if len(args) != 1:
        send(sock, "Usage: block <user>")
        return
    username = current_username(sock)
    if not username:
        send(sock, "Login or use guest to block users.")
        return
    target = args[0]
    if target == username:
        send(sock, "You cannot block yourself.")
        return
    with lock:
        if username in accounts:
            b = accounts[username].setdefault("blocked", [])
            if target in b:
                send(sock, f"{target} already blocked.")
                return
            b.append(target)
            save_accounts(accounts)
            send(sock, f"{target} blocked (persisted).")
        else:
            clients[sock].setdefault("blocked_session", set()).add(target)
            send(sock, f"{target} blocked for this session.")

def handle_unblock(sock, args):
    if len(args) != 1:
        send(sock, "Usage: unblock <user>")
        return
    username = current_username(sock)
    if not username:
        send(sock, "Login or use guest to unblock users.")
        return
    target = args[0]
    with lock:
        if username in accounts:
            b = accounts[username].get("blocked", [])
            if target in b:
                b.remove(target)
                save_accounts(accounts)
                send(sock, f"{target} unblocked.")
                return
            else:
                send(sock, f"{target} was not blocked.")
                return
        else:
            bs = clients[sock].get("blocked_session", set())
            if target in bs:
                bs.discard(target)
                send(sock, f"{target} unblocked for this session.")
                return
            send(sock, f"{target} was not blocked in this session.")

def handle_say(sock, args):
    if len(args) < 2:
        send(sock, "Usage: say <room#> <message>")
        return
    username = current_username(sock)
    if not username:
        send(sock, "Login or use guest to say messages in rooms.")
        return
    try:
        rid = int(args[0])
    except:
        send(sock, "Invalid room number.")
        return
    msg = " ".join(args[1:])
    with lock:
        rinfo = rooms.get(rid)
        if not rinfo:
            send(sock, "Room does not exist.")
            return
        if username not in rinfo['members']:
            send(sock, "You are not a member of that room.")
            return
        # deliver to members respecting blocks
        for member in list(rinfo['members']):
            if member == username:
                continue
            # check if member blocked sender
            acct = accounts.get(member, {})
            if username in acct.get("blocked", []):
                continue
            # session-only block
            clientinfo = None
            for s, info in clients.items():
                if info.get('username') == member:
                    clientinfo = info
                    break
            if clientinfo and username in clientinfo.get("blocked_session", set()):
                continue
            msock = users_online.get(member)
            if msock:
                send(msock, f"[Room {rid}] {username}: {msg}")
    send(sock, f"Message sent to room {rid}.")

def handle_quit(sock, args):
    # send goodbye and close connection
    send(sock, goodbyeMsg)
    safe_remove_client(sock)

COMMANDS = {
    'register': handle_register,
    'login': handle_login,
    'guest': handle_guest,
    'who': handle_who,
    'status': handle_status,
    'info': handle_info,
    'help': handle_help,
    'start': handle_start,
    'rooms': handle_rooms,
    'join': handle_join,
    'leave': handle_leave,
    'shout': handle_shout,
    'tell': handle_tell,
    'block': handle_block,
    'unblock': handle_unblock,
    'say': handle_say,
    'quit': handle_quit,
    'exit': handle_quit
}

def parse_command(line):
    parts = line.strip().split()
    if not parts:
        return None, []
    cmd = parts[0].lower()
    args = parts[1:]
    return cmd, args

def client_thread(sock, addr):
    # initialize client record
    with lock:
        clients[sock] = {'addr': addr, 'username': None, 'blocked_session': set(), 'info': ''}
    # pre-login banner
    if beforeLoginMsg:
        send(sock, beforeLoginMsg)
    send(sock, "Welcome to Internet Chat Server.")
    send(sock, "You may login with: login <user> <passwd> or type 'guest' to continue as guest.")
    send(sock, "Type 'help' for a list of commands.")
    try:
        buf = b""
        while True:
            username = current_username(sock)
            prompt = f"{username if username else 'Guest'}> "
            send(sock, prompt)
            try:
                data = sock.recv(4096)
            except Exception:
                break
            if not data:
                break
            # append and split on newline (handle telnet CRLF)
            try:
                text = data.decode("utf-8", errors="ignore")
            except:
                text = data.decode("latin-1", errors="ignore")
            # some telnet clients send data in chunks; process each line separately
            lines = text.replace('\r', '').split('\n')
            for raw in lines:
                line = raw.strip()
                if not line:
                    continue
                cmd, args = parse_command(line)
                if cmd is None:
                    continue
                # allow shorthand 'guest' with no args
                handler = COMMANDS.get(cmd)
                if handler:
                    try:
                        handler(sock, args)
                        # if handler closed the socket via safe_remove_client, break reading
                        if sock.fileno() == -1:
                            return
                    except Exception as e:
                        # report but keep server alive
                        send(sock, f"Error executing command '{cmd}': {e}")
                else:
                    send(sock, "Unsupported command. Type 'help' for a list of commands.")
    finally:
        # cleanup
        safe_remove_client(sock)

def start_server(port):
    loadMsgs()
    # reuse address
    s = socket(AF_INET, SOCK_STREAM)
    s.setsockopt(SOL_SOCKET, SO_REUSEADDR, 1)
    # bind to all interfaces
    try:
        h = ''
        s.bind((h, int(port)))
    except Exception as e:
        print(f"Failed to bind to port {port}: {e}")
        sys.exit(1)
    s.listen(5)
    print(f"Server listening on port {port} ...")
    try:
        while True:
            sock, addr = s.accept()
            print("Receive client connection from ", addr)
            p = threading.Thread(target=client_thread, args=(sock, addr), daemon=True)
            p.start()
    except KeyboardInterrupt:
        print("Server shutting down (KeyboardInterrupt).")
    finally:
        s.close()

if __name__ == "__main__":
    if len(sys.argv) < 2:
        print("Usage: python3 assignment4_provided.py <port>")
        sys.exit(1)
    start_server(sys.argv[1])


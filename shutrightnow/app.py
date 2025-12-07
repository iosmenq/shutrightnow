# app.py  -- UPDATED (robust remote iOS commands, PTY, better fallbacks)
from flask import Flask, render_template, request, jsonify, send_from_directory
import platform, subprocess, shlex, os
import os.path

# optional ssh lib
try:
    import paramiko
    PARAMIKO_OK = True
except Exception:
    PARAMIKO_OK = False

app = Flask(__name__, template_folder="templates")

def find_html_file_in_templates():
    """Templates klasöründe .html uzantılı dosya arar"""
    templates_dir = os.path.join(app.root_path, 'templates')
    
    # Templates klasörü yoksa oluştur
    if not os.path.exists(templates_dir):
        os.makedirs(templates_dir, exist_ok=True)
        return None
    
    for file in os.listdir(templates_dir):
        if file.lower().endswith('.html'):
            return file  # Sadece dosya adını döndür
    return None

@app.route('/favicon.ico')
def favicon():
    """Kök dizindeki favicon.ico'yu sunar"""
    try:
        return send_from_directory(os.path.join(app.root_path),
                                  'favicon.ico', 
                                  mimetype='image/vnd.microsoft.icon')
    except:
        # Favicon bulunamazsa 404 döndür
        return '', 404

def run_cmd_blocking(cmd):
    try:
        p = subprocess.run(cmd, shell=True, capture_output=True, text=True, timeout=60)
        return {"ok": True, "cmd": cmd, "stdout": p.stdout.strip(), "stderr": p.stderr.strip(), "ret": p.returncode}
    except Exception as e:
        return {"ok": False, "error": str(e), "cmd": cmd}

def exec_background(cmd):
    try:
        args = shlex.split(cmd)
        subprocess.Popen(args, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
        return {"ok": True, "cmd": cmd, "started": True}
    except Exception:
        try:
            subprocess.Popen(cmd, shell=True, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
            return {"ok": True, "cmd": cmd, "started": True, "note":"shell-fallback"}
        except Exception as e:
            return {"ok": False, "error": str(e), "cmd": cmd}

def do_shutdown():
    os_type = platform.system()
    if os_type == "Windows":
        return exec_background("shutdown /s /t 0")
    elif os_type == "Linux":
        return exec_background("sudo shutdown now")
    elif os_type == "Darwin":
        return exec_background("sudo shutdown -h now")
    return {"ok": False, "error": f"Unsupported OS: {os_type}"}

def do_restart():
    os_type = platform.system()
    if os_type == "Windows":
        return exec_background("shutdown /r /t 0")
    elif os_type == "Linux":
        return exec_background("sudo reboot")
    elif os_type == "Darwin":
        return exec_background("sudo shutdown -r now")
    return {"ok": False, "error": f"Unsupported OS: {os_type}"}

def do_sleep():
    os_type = platform.system()
    if os_type == "Windows":
        return exec_background('rundll32.exe powrprof.dll,SetSuspendState 0,1,0')
    elif os_type == "Linux":
        return exec_background("systemctl suspend")
    elif os_type == "Darwin":
        return exec_background("pmset sleepnow")
    return {"ok": False, "error": f"Unsupported OS: {os_type}"}

@app.route("/")
def index():
    # Templates klasöründe HTML dosyası ara
    html_file = find_html_file_in_templates()
    if html_file:
        # Flask'in render_template fonksiyonunu kullan
        return render_template(html_file, paramiko_ok=PARAMIKO_OK)
    else:
        # HTML dosyası bulunamazsa basit bir hata mesajı göster
        return """
        <!DOCTYPE html>
        <html>
        <head>
            <title>Error - No HTML File Found</title>
            <link rel="icon" href="/favicon.ico" type="image/x-icon">
            <style>
                body { font-family: Arial, sans-serif; padding: 40px; text-align: center; }
                .container { max-width: 600px; margin: 0 auto; }
                code { background: #f5f5f5; padding: 10px; border-radius: 5px; }
            </style>
        </head>
        <body>
            <div class="container">
                <h1>⚠️ Error: No HTML file found in templates directory</h1>
                <p>Please place an HTML file in the <code>templates</code> folder.</p>
                <p>Current directory: <code>""" + os.getcwd() + """</code></p>
                <p>Templates directory: <code>""" + os.path.join(os.getcwd(), 'templates') + """</code></p>
                <p>Files in root directory: <code>""" + ", ".join(os.listdir()) + """</code></p>
                
                <h3>Quick Fix:</h3>
                <ol style="text-align: left; max-width: 400px; margin: 0 auto;">
                    <li>Create a folder named <code>templates</code></li>
                    <li>Place your HTML file inside it</li>
                    <li>Restart the Flask app</li>
                </ol>
            </div>
        </body>
        </html>
        """

@app.route("/action", methods=["POST"])
def action():
    cmd = request.form.get("command", "")
    if cmd == "shutdown":
        res = do_shutdown()
    elif cmd == "restart":
        res = do_restart()
    elif cmd == "sleep":
        res = do_sleep()
    else:
        res = {"ok": False, "error": "Unknown command"}
    return jsonify(res), (202 if res.get("started") else 200)

def _build_ios_command(action):
    """
    Return a robust shell string that tries multiple fallbacks for the requested action.
    We wrap many alternatives so commands work on different jailbreak setups.
    """
    if action == "respring":
        # Try sbreload, ldrestart, killall variants (absolute paths and bare)
        return (
            "( /usr/bin/sbreload 2>/dev/null || sbreload 2>/dev/null || "
            "/usr/bin/ldrestart 2>/dev/null || ldrestart 2>/dev/null || "
            "/usr/bin/killall SpringBoard 2>/dev/null || killall SpringBoard 2>/dev/null || "
            "killall -9 SpringBoard 2>/dev/null ) || true"
        )
    if action == "ldrestart":
        return (
            "( /usr/bin/ldrestart 2>/dev/null || ldrestart 2>/dev/null || "
            "/usr/bin/sbreload 2>/dev/null || sbreload 2>/dev/null || "
            "killall SpringBoard 2>/dev/null ) || true"
        )
    if action == "launchctl_userspace":
        # WARNING: may cause a full reboot / kernel differences on some firmwares
        return "( launchctl reboot userspace 2>/dev/null || launchctl reboot userspace ) || true"
    if action == "safe_mode":
        # Try several SIGSEGV forms; last fallback is kill -SEGV <pid_of_SpringBoard> (best-effort)
        # We try to target SpringBoard using killall variants or find its pid.
        return (
            "( killall -SEGV SpringBoard 2>/dev/null || killall -SIGSEGV SpringBoard 2>/dev/null || "
            "killall -s SEGV SpringBoard 2>/dev/null || "
            "pkill -f SpringBoard 2>/dev/null || "
            "pid=$(pgrep -fx SpringBoard || true) && [ -n \"$pid\" ] && kill -SEGV $pid ) || true"
        )
    if action == "reboot":
        return "( /sbin/reboot 2>/dev/null || reboot 2>/dev/null ) || true"
    # default safe echo
    return f"echo 'unknown action: {action}'"

@app.route("/remote_action", methods=["POST"])
def remote_action():
    if not PARAMIKO_OK:
        return jsonify({"ok": False, "error": "Paramiko not installed. Run: pip install paramiko"})

    host = request.form.get("host", "").strip()
    user = request.form.get("user", "").strip()
    pwd = request.form.get("password", "").strip()
    device = request.form.get("device", "ios")
    action = request.form.get("action", "respring")

    if not host or not user or not pwd:
        return jsonify({"ok": False, "error": "host, user and password required"})

    # build remote command robustly
    if device == "ios":
        remote_cmd = _build_ios_command(action)
    else:  # android
        if action == "reboot_root":
            remote_cmd = "( su -c reboot 2>/dev/null || su -c 'reboot' ) || true"
        elif action == "reboot":
            remote_cmd = "( /sbin/reboot 2>/dev/null || reboot 2>/dev/null ) || true"
        else:
            remote_cmd = f"echo 'unknown action: {action}'"

    try:
        ssh = paramiko.SSHClient()
        ssh.set_missing_host_key_policy(paramiko.AutoAddPolicy())
        ssh.connect(hostname=host, username=user, password=pwd, timeout=15)

        # run with a PTY to increase compatibility for commands that expect a tty
        stdin, stdout, stderr = ssh.exec_command(remote_cmd, get_pty=True)
        out = stdout.read().decode().strip()
        err = stderr.read().decode().strip()
        ret = stdout.channel.recv_exit_status() if stdout.channel is not None else None

        ssh.close()
        return jsonify({"ok": True, "cmd": remote_cmd, "ret": ret, "stdout": out, "stderr": err})
    except Exception as e:
        # include remote_cmd in error to help debugging
        return jsonify({"ok": False, "error": str(e), "cmd": remote_cmd})

if __name__ == "__main__":
    app.run(host="0.0.0.0", port=5000, debug=True)
"""Envoie un fichier de code PyQGIS à la Passerelle Claude et affiche la réponse.
Usage : python qgis_run.py fichier.py [--reset]"""
import json
import os
import socket
import sys

TOKEN = os.path.expandvars(r'%APPDATA%\QGIS\QGIS3\profiles\default\claude_bridge_token.txt')

code = open(sys.argv[1], encoding='utf-8').read()
token = open(TOKEN, encoding='utf-8').read().strip()
req = {'token': token, 'code': code, 'reset': '--reset' in sys.argv}
s = socket.create_connection(('127.0.0.1', 47650), timeout=600)
s.sendall(json.dumps(req).encode('utf-8') + b'\n')
buf = b''
while not buf.endswith(b'\n'):
    chunk = s.recv(65536)
    if not chunk:
        break
    buf += chunk
r = json.loads(buf.decode('utf-8'))
sys.stdout.reconfigure(encoding='utf-8')
print(r['stdout'], end='')
if r['stderr']:
    print('--- stderr\n' + r['stderr'])
if not r['ok']:
    print('--- ERREUR\n' + (r['error'] or ''))
    sys.exit(1)

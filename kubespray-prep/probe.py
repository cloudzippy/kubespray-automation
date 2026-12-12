"""Fixed private peer checks. No credentials, redirects or proxy use."""
import http.client
import ipaddress
import json
import re
import socket
import ssl
import subprocess
import sys

PRIVATE = tuple(map(ipaddress.ip_network, ('10.0.0.0/8','172.16.0.0/12','192.168.0.0/16')))


def validate(src, interface, *peers):
    devices = set()
    for addr in (src, *peers):
        if not any(ipaddress.IPv4Address(addr) in net for net in PRIVATE):
            sys.exit('Expected RFC1918 inventory ip: ' + addr)
    for dst in peers:
        route = json.loads(subprocess.check_output(['ip','-j','route','get',dst]))[0]
        name = route['dev']
        if (route.get('prefsrc') != src or name == 'lo' or
                not re.fullmatch(r'[a-zA-Z0-9_.-]+', name) or
                interface not in ('auto', name)):
            sys.exit(f'Unexpected private route to {dst}: {route}')
        devices.add(name)
    if len(devices) != 1:
        sys.exit('Expected one private interface')
    print(devices.pop())


def probe(src, dst, port):
    try:
        if port == 6443:
            # Reachability only. Skip TLS verification deliberately and send no credentials.
            con = http.client.HTTPSConnection(dst, port, timeout=5,
                source_address=(src,0), context=ssl._create_unverified_context())  # nosec B323
            try:
                con.request('GET','/api/v1/namespaces/kube-public/configmaps/cluster-info')
                resp = con.getresponse()
                if resp.status != 200:
                    return False, f'HTTP {resp.status} (endpoint reached)'
                body = json.loads(resp.read(1048576))
                ok = isinstance(body, dict) and body.get('kind') == 'ConfigMap' and body.get('metadata',{}).get('name') == 'cluster-info'
                return ok, 'HTTP 200 cluster-info' if ok else 'Unexpected response'
            finally:
                con.close()
        with socket.create_connection((dst,port), timeout=4, source_address=(src,0)):
            return True, 'connected'
    except (OSError, ValueError, http.client.HTTPException) as exc:
        return False, str(exc)


def test(src, master, stage, strict, *peers):
    failed = False
    for dst in peers:
        label = f'{src} -> {dst}'
        try:
            result = subprocess.run(['ping','-I',src,'-c','1','-W','2',dst],
                                    capture_output=True, timeout=4)
            ping = result.returncode == 0
        except (OSError, subprocess.TimeoutExpired):
            ping = False
        ssh, detail = probe(src,dst,22)
        reachable = ping or ssh
        print(label, 'ICMP', 'OK' if ping else 'blocked/unavailable', 'TCP/22',detail)
        if not reachable or (strict == 'yes' and not ping):
            failed = True
            print(label, 'FAIL peer reachability (verify ICMP/SSH policy)')
        if dst == master or src == master:
            port = 6443 if dst == master else 10250
            required = stage == 'cluster' or (stage == 'join' and port == 6443)
            ok, detail = probe(src,dst,port)
            print(label, port, 'PASS' if ok else ('FAIL' if required else 'PENDING'), detail)
            failed |= required and not ok
    return int(failed)


if __name__ == '__main__':
    sys.exit({'validate':validate,'test':test}[sys.argv[1]](*sys.argv[2:]))

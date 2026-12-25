"""Turn home-network hosting on or off for Self-Tape Studio.

  venv\\Scripts\\python.exe network.py enable     set a PIN, make HTTPS certificates, listen on the home network
  venv\\Scripts\\python.exe network.py disable    back to this-computer-only (keeps the certificates)
  venv\\Scripts\\python.exe network.py status

Certificates come from a small certificate authority made on this machine. It is limited (name
constraints) to this computer's names and private home-network addresses, so even if its key leaked it
could not be used to impersonate real websites. Devices trust it by installing certs\\selftape-home-ca.crt.
"""
import datetime, getpass, hashlib, ipaddress, json, os, secrets, socket, sys

from cryptography import x509
from cryptography.hazmat.primitives import hashes, serialization
from cryptography.hazmat.primitives.asymmetric import ec
from cryptography.x509.oid import ExtendedKeyUsageOID, NameOID

HERE = os.path.dirname(os.path.abspath(__file__))
CERTS = os.path.join(HERE, "certs")
CONFIG = os.path.join(HERE, "server.json")
PRIVATE_NETS = ["10.0.0.0/8", "172.16.0.0/12", "192.168.0.0/16", "127.0.0.0/8"]


def load_config():
    if os.path.exists(CONFIG):
        with open(CONFIG) as fh:
            return json.load(fh)
    return {}


def save_config(cfg):
    with open(CONFIG, "w") as fh:
        json.dump(cfg, fh, indent=1)


def hash_pin(pin, salt):
    return hashlib.pbkdf2_hmac("sha256", pin.encode(), bytes.fromhex(salt), 200_000).hex()


def host_names():
    h = socket.gethostname()
    ips = {"127.0.0.1"}
    for info in socket.getaddrinfo(h, None, socket.AF_INET):
        ip = ipaddress.ip_address(info[4][0])
        if ip.is_private:
            ips.add(str(ip))
    return [h, h.lower() + ".local", "localhost"], sorted(ips, key=lambda s: tuple(map(int, s.split("."))))


def write_key(path, key):
    with open(path, "wb") as fh:
        fh.write(key.private_bytes(serialization.Encoding.PEM, serialization.PrivateFormat.PKCS8, serialization.NoEncryption()))


def make_certs():
    os.makedirs(CERTS, exist_ok=True)
    names, ips = host_names()
    now = datetime.datetime.now(datetime.timezone.utc)
    ca_key_path, ca_crt_path = os.path.join(CERTS, "ca.key"), os.path.join(CERTS, "selftape-home-ca.crt")
    ca = None
    if os.path.exists(ca_key_path):
        with open(ca_crt_path, "rb") as fh:
            ca = x509.load_pem_x509_certificate(fh.read())
        if names[0] not in ca.subject.rfc4514_string():  # folder was copied from another PC: that CA can't vouch for this one
            print("Certificates belong to another computer; making new ones for this PC.")
            ca = None
        else:
            with open(ca_key_path, "rb") as fh:
                ca_key = serialization.load_pem_private_key(fh.read(), None)
    if ca is None:
        ca_key = ec.generate_private_key(ec.SECP256R1())
        subject = x509.Name([x509.NameAttribute(NameOID.COMMON_NAME, f"Self-Tape Studio home CA ({names[0]})")])
        ca = (x509.CertificateBuilder().subject_name(subject).issuer_name(subject).public_key(ca_key.public_key())
              .serial_number(x509.random_serial_number()).not_valid_before(now - datetime.timedelta(days=1))
              .not_valid_after(now + datetime.timedelta(days=3650))
              .add_extension(x509.BasicConstraints(ca=True, path_length=0), critical=True)
              .add_extension(x509.KeyUsage(False, False, False, False, False, True, True, False, False), critical=True)
              .add_extension(x509.NameConstraints(
                  permitted_subtrees=[x509.DNSName(n) for n in names] + [x509.IPAddress(ipaddress.ip_network(n)) for n in PRIVATE_NETS],
                  excluded_subtrees=None), critical=True)
              .add_extension(x509.SubjectKeyIdentifier.from_public_key(ca_key.public_key()), critical=False)
              .sign(ca_key, hashes.SHA256()))
        write_key(ca_key_path, ca_key)
        with open(ca_crt_path, "wb") as fh:
            fh.write(ca.public_bytes(serialization.Encoding.PEM))
        with open(os.path.join(CERTS, "selftape-home-ca.cer"), "wb") as fh:  # DER copy: what Windows/Android/iOS installers prefer
            fh.write(ca.public_bytes(serialization.Encoding.DER))
    key = ec.generate_private_key(ec.SECP256R1())
    cert = (x509.CertificateBuilder()
            .subject_name(x509.Name([x509.NameAttribute(NameOID.COMMON_NAME, names[0])]))
            .issuer_name(ca.subject).public_key(key.public_key()).serial_number(x509.random_serial_number())
            .not_valid_before(now - datetime.timedelta(days=1)).not_valid_after(now + datetime.timedelta(days=397))
            .add_extension(x509.SubjectAlternativeName([x509.DNSName(n) for n in names] + [x509.IPAddress(ipaddress.ip_address(i)) for i in ips]), critical=False)
            .add_extension(x509.BasicConstraints(ca=False, path_length=None), critical=True)
            .add_extension(x509.KeyUsage(True, False, False, False, False, False, False, False, False), critical=True)
            .add_extension(x509.ExtendedKeyUsage([ExtendedKeyUsageOID.SERVER_AUTH]), critical=False)
            .add_extension(x509.AuthorityKeyIdentifier.from_issuer_public_key(ca_key.public_key()), critical=False)
            .sign(ca_key, hashes.SHA256()))
    write_key(os.path.join(CERTS, "server.key"), key)
    with open(os.path.join(CERTS, "server.crt"), "wb") as fh:
        fh.write(cert.public_bytes(serialization.Encoding.PEM) + ca.public_bytes(serialization.Encoding.PEM))
    return names, ips


def enable(pin=None):
    if pin is None:
        pin = getpass.getpass("Choose a PIN for the studio (6+ digits): ").strip()
        if pin != getpass.getpass("Type it again: ").strip():
            sys.exit("PINs didn't match. Nothing changed.")
    if not (pin.isdigit() and len(pin) >= 6):
        sys.exit("Use at least 6 digits. Nothing changed.")
    names, ips = make_certs()
    cfg = load_config()
    salt = secrets.token_hex(16)
    cfg.update({"host": "0.0.0.0", "tls": True, "pin_salt": salt, "pin_hash": hash_pin(pin, salt),
                "cookie_secret": secrets.token_hex(32)})  # new secret signs everyone out of the old PIN
    save_config(cfg)
    port = cfg.get("port", 8650)
    print("Home-network hosting is ON. Restart the studio, then open one of:")
    for n in names[:2] + [i for i in ips if i != "127.0.0.1"]:
        print(f"   https://{n}:{port}")
    print(r"Each device trusts the studio once: open the address, tap 'Set up this device'.")


def disable():
    cfg = load_config()
    cfg.update({"host": "127.0.0.1", "tls": False})
    save_config(cfg)
    print("Home-network hosting is OFF (this computer only). Restart the studio.")


def status():
    cfg = load_config()
    print(json.dumps({k: v for k, v in cfg.items() if k not in ("pin_hash", "pin_salt", "cookie_secret")}, indent=1))
    print("PIN set:", bool(cfg.get("pin_hash")))


if __name__ == "__main__":
    cmd = sys.argv[1] if len(sys.argv) > 1 else "status"
    {"enable": lambda: enable(os.environ.get("SELFTAPE_PIN")), "disable": disable, "status": status}.get(cmd, status)()

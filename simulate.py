# simulate.py
import time, json, base64, requests, random
from cryptography.hazmat.primitives.asymmetric import ec
from cryptography.hazmat.primitives import serialization, hashes
from cryptography.hazmat.primitives.kdf.hkdf import HKDF
from cryptography.hazmat.primitives.ciphers.aead import ChaCha20Poly1305
from cryptography.hazmat.primitives.hashes import SHA3_256

SERVER = "http://127.0.0.1:5000"

def generate_keypair():
    priv = ec.generate_private_key(ec.SECP256R1())
    pub = priv.public_key()
    return priv, pub

def pub_pem(pub):
    return pub.public_bytes(encoding=serialization.Encoding.PEM,
                            format=serialization.PublicFormat.SubjectPublicKeyInfo)

def derive_shared_key(priv, peer_pub_pem):
    peer = serialization.load_pem_public_key(peer_pub_pem)
    shared = priv.exchange(ec.ECDH(), peer)
    hkdf = HKDF(algorithm=hashes.SHA256(), length=32, salt=None, info=b'handshake')
    return hkdf.derive(shared)

def sha3_hex(b: bytes):
    digest = hashes.Hash(SHA3_256())
    digest.update(b)
    return digest.finalize().hex()

def random_reading():
    return {
        "temperature": round(random.uniform(18,36),2),
        "humidity": round(random.uniform(25,80),2),
        "co2": round(random.uniform(350,1400),1),
        "pm25": round(random.uniform(5,200),2)
    }

def main():
    priv, pub = generate_keypair()
    r = requests.post(SERVER + "/register_node", json={"pubkey": pub_pem(pub).decode()})
    if r.status_code != 200:
        print("Register failed:", r.text); return
    data = r.json()
    node_id = data["node_id"]
    server_pub = data["server_pubkey"].encode()
    key = derive_shared_key(priv, server_pub)
    aead = ChaCha20Poly1305(key)
    nonce_counter = 0
    print("Registered as:", node_id)
    while True:
        payload = {"node_id": node_id, "timestamp": time.time(), "data": random_reading()}
        pt = json.dumps(payload).encode()
        h = sha3_hex(pt).encode()
        nonce = nonce_counter.to_bytes(12, "big")
        ct = aead.encrypt(nonce, pt, h)
        body = {"node_id": node_id, "nonce": base64.b64encode(nonce).decode(), "ciphertext": base64.b64encode(ct).decode(), "hash": h.decode()}
        try:
            r = requests.post(SERVER + "/ingest", json=body, timeout=5)
            print("Sent:", payload["data"], "->", r.json().get("status"))
        except Exception as e:
            print("Error sending:", e)
        nonce_counter += 1
        time.sleep(2)

if __name__ == "__main__":
    main()

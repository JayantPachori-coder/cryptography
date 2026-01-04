# server.py
import os, time, json, base64
from flask import Flask, request, jsonify, render_template
import pandas as pd, numpy as np, joblib

# ---------------- Crypto ----------------
from cryptography.hazmat.primitives.asymmetric import ec
from cryptography.hazmat.primitives import serialization, hashes
from cryptography.hazmat.primitives.kdf.hkdf import HKDF
from cryptography.hazmat.primitives.ciphers.aead import ChaCha20Poly1305
from cryptography.hazmat.primitives.hashes import SHA3_256

# ---------------- ML ----------------
from sklearn.ensemble import RandomForestRegressor
from sklearn.model_selection import train_test_split
from sklearn.metrics import mean_absolute_error

# ---------------- Paths ----------------
MODEL_FILE = "aqi_model.joblib"
DATASET_CSV = "environment_data.csv"

app = Flask(__name__, template_folder="templates")

# Store latest decrypted samples
SAMPLES = []


# =========================================================
#                    CRYPTO HELPERS
# =========================================================
def generate_ecc_keypair():
    priv = ec.generate_private_key(ec.SECP256R1())
    return priv, priv.public_key()


def public_pem(public_key):
    return public_key.public_bytes(
        encoding=serialization.Encoding.PEM,
        format=serialization.PublicFormat.SubjectPublicKeyInfo
    )


def derive_shared_key(server_priv, client_pub_pem: bytes):
    client_pub = serialization.load_pem_public_key(client_pub_pem)
    shared_secret = server_priv.exchange(ec.ECDH(), client_pub)

    hkdf = HKDF(
        algorithm=hashes.SHA256(),
        length=32,
        salt=None,
        info=b"handshake"
    )

    return hkdf.derive(shared_secret)


def sha3_256_hex(data: bytes) -> str:
    digest = hashes.Hash(SHA3_256())
    digest.update(data)
    return digest.finalize().hex()


# =========================================================
#                    SERVER KEYPAIR
# =========================================================
SERVER_PRIV, SERVER_PUB = generate_ecc_keypair()
SERVER_PUB_PEM = public_pem(SERVER_PUB).decode()

SESSION_KEYS = {}  # node_id → symmetric key


# =========================================================
#                    MACHINE LEARNING
# =========================================================
def train_and_save_model():
    """Load or train AQI prediction model"""
    if os.path.exists(MODEL_FILE):
        return joblib.load(MODEL_FILE)

    if os.path.exists(DATASET_CSV):
        df = pd.read_csv(DATASET_CSV)
    else:
        # Fallback random dataset
        n = 1000
        temps = np.random.uniform(10, 40, n)
        hum = np.random.uniform(20, 90, n)
        co2 = np.random.uniform(300, 1500, n)
        pm = np.random.uniform(1, 300, n)
        aqi = 0.5 * pm + 0.1 * (co2 / 10) + np.random.normal(0, 10, n)

        df = pd.DataFrame({
            "temperature": temps,
            "humidity": hum,
            "co2": co2,
            "pm25": pm,
            "aqi": aqi
        })

    X = df[["temperature", "humidity", "co2", "pm25"]]
    y = df["aqi"]

    X_train, X_test, y_train, y_test = train_test_split(
        X, y, test_size=0.2, random_state=42
    )

    model = RandomForestRegressor(n_estimators=100, random_state=42)
    model.fit(X_train, y_train)

    preds = model.predict(X_test)
    print("Trained model MAE:", mean_absolute_error(y_test, preds))

    joblib.dump(model, MODEL_FILE)
    return model


MODEL = train_and_save_model()


def predict_aqi(sample: dict) -> float:
    X = [[sample["temperature"], sample["humidity"], sample["co2"], sample["pm25"]]]
    return float(MODEL.predict(X)[0])


# =========================================================
#                    FLASK ROUTES
# =========================================================

@app.route("/")
def index():
    return render_template("index.html")


# ---------------- Node Registration ----------------
@app.route("/register_node", methods=["POST"])
def register_node():
    data = request.get_json()
    node_pub = data.get("pubkey")

    if not node_pub:
        return jsonify({"error": "missing pubkey"}), 400

    node_id = f"node_{int(time.time()*1000)}"

    try:
        shared_key = derive_shared_key(SERVER_PRIV, node_pub.encode())
    except Exception as e:
        return jsonify({"error": "invalid pubkey", "detail": str(e)}), 400

    SESSION_KEYS[node_id] = shared_key

    return jsonify({
        "node_id": node_id,
        "server_pubkey": SERVER_PUB_PEM
    })


# ---------------- Encrypted IoT Data ----------------
@app.route("/ingest", methods=["POST"])
def ingest():
    body = request.get_json()
    node_id = body.get("node_id")

    if node_id not in SESSION_KEYS:
        return jsonify({"status": "unknown_node"}), 400

    try:
        nonce = base64.b64decode(body["nonce"])
        ciphertext = base64.b64decode(body["ciphertext"])
        hash_hex = body["hash"]
    except:
        return jsonify({"status": "bad_request"}), 400

    key = SESSION_KEYS[node_id]

    try:
        aead = ChaCha20Poly1305(key)
        plaintext = aead.decrypt(nonce, ciphertext, hash_hex.encode())
    except Exception:
        return jsonify({"status": "decrypt_failed"}), 400

    # Integrity check
    if sha3_256_hex(plaintext) != hash_hex:
        return jsonify({"status": "integrity_failed"}), 400

    raw = json.loads(plaintext.decode())

    # ----------- FIXED UNIFIED SAMPLE FORMAT ----------
    sample = {
        "timestamp": raw.get("timestamp", time.time()),
        "data": {
            "temperature": raw["data"]["temperature"],
            "humidity": raw["data"]["humidity"],
            "co2": raw["data"]["co2"],
            "pm25": raw["data"]["pm25"]
        }
    }

    SAMPLES.insert(0, sample)
    if len(SAMPLES) > 500:
        SAMPLES.pop()

    return jsonify({"status": "ok"})


# ---------------- Get recent samples ----------------
@app.route("/api/recent")
def api_recent():
    return jsonify(SAMPLES[:100])


# ---------------- Predict AQI ----------------
@app.route("/api/predict", methods=["POST"])
def api_predict():
    body = request.get_json()
    sample = body.get("sample")

    if not sample:
        return jsonify({"error": "sample missing"}), 400

    try:
        pred = predict_aqi(sample)
    except Exception as e:
        return jsonify({"error": "prediction_failed", "detail": str(e)}), 500

    return jsonify({"predicted_aqi": pred})


# ---------------- Metrics API for Analytics Page ----------------
@app.route("/api/metrics")
def api_metrics():
    """Return entropy, correlation, PSNR-like metric of readings"""
    if not SAMPLES:
        return jsonify({"error": "no data"}), 400

    temps = np.array([s["data"]["temperature"] for s in SAMPLES])
    hums = np.array([s["data"]["humidity"] for s in SAMPLES])
    pm = np.array([s["data"]["pm25"] for s in SAMPLES])
    co2 = np.array([s["data"]["co2"] for s in SAMPLES])

    # -------- Entropy (Shannon entropy in bits) --------
    hist, _ = np.histogram(temps, bins=10)
    prob = hist / np.sum(hist)
    entropy = -np.sum([p * np.log2(p) for p in prob if p > 0])

    # -------- Correlation between temperature and PM2.5 --------
    corr = float(np.corrcoef(temps, pm)[0][1])

    # -------- PSNR-like metric (non-image, relative scale) --------
    mse = np.mean((temps - pm) ** 2)
    psnr = float(20 * np.log10(100 / (np.sqrt(mse) + 1e-9)))

    return jsonify({
        "entropy": float(entropy),
        "correlation": corr,
        "psnr": psnr
    })


# =========================================================
#                    MAIN
# =========================================================
if __name__ == "__main__":
    print("🚀 Server running at http://127.0.0.1:5000")
    app.run(debug=True)

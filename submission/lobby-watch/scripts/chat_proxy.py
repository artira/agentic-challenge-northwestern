from flask import Flask, request, jsonify
from flask_cors import CORS
import requests
import os

app = Flask(__name__)
CORS(app)

@app.route("/api/chat", methods=["POST"])
def chat():
    api_key = os.environ.get("ANTHROPIC_API_KEY", "")
    if not api_key:
        return jsonify({"error": "Set ANTHROPIC_API_KEY env var"}), 500
    body = request.get_json(force=True, silent=True) or {}
    resp = requests.post(
        "https://api.anthropic.com/v1/messages",
        headers={"x-api-key": api_key, "anthropic-version": "2023-06-01", "content-type": "application/json"},
        json={"model": "claude-sonnet-4-20250514", "max_tokens": 1000,
              "system": "You are an investigative journalism assistant analyzing congressional lobbying data 2022-2026. Findings: Tencent $7.25M with McEntee (Asst to President) lobbying to remove trade restrictions; Hanwha $7.55M with former Deputy NSA lobbying for Korean defense co praised by Sen Cotton; Ballard Partners hub for 3 foreign clients $20M+; Nippon Steel $8.17M with Dick Gephardt personally registered plus McConnell and Schumer chiefs of staff; Korea Zinc $4.49M with gov equity stakes. Be specific with names, amounts, filing counts.",
              "messages": body.get("messages", [])}
    )
    return jsonify(resp.json())

if __name__ == "__main__":
    print("API key:", "SET" if os.environ.get("ANTHROPIC_API_KEY") else "MISSING")
    app.run(port=5002)

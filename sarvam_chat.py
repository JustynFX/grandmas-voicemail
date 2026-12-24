import os
from pathlib import Path

from sarvamai import SarvamAI


api_key = os.environ.get("SARVAM_API_KEY")
if not api_key:
    env_file = Path(__file__).with_name(".env")
    if env_file.exists():
        for line in env_file.read_text(encoding="utf-8").splitlines():
            name, separator, value = line.partition("=")
            if separator and name.strip() == "SARVAM_API_KEY":
                api_key = value.strip().strip("\"'")
                break

if not api_key:
    raise RuntimeError("Set SARVAM_API_KEY in .env or the environment before running.")

client = SarvamAI(api_subscription_key=api_key)
response = client.chat.completions_v2(
    model="glm5.3",
    messages=[{"role": "user", "content": "Say hello."}],
    max_tokens=4000,
)

print(response.choices[0].message.content)

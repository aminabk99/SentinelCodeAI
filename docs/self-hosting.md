# Running it as a GitHub App on your own machine

Most people should use the [GitHub Action](../README.md#install) instead. Run the
server yourself if you want reviews to use your own hardware, or don't want the
model on GitHub's runners.

You need Python 3.11+, [Ollama](https://ollama.com), a tunnel such as [ngrok](https://ngrok.com), and a GitHub account.

**1. Clone & install**
```bash
git clone https://github.com/aminabk99/SentinelCodeAI
cd SentinelCodeAI
python -m venv venv && source venv/Scripts/activate  # Windows
pip install -r requirements.txt
```

**2. Pull the model** (~4.7GB)
```bash
ollama pull qwen2.5-coder:7b
```

**3. Create a GitHub App**
- GitHub → Settings → Developer Settings → GitHub Apps → **New GitHub App**
- Permissions: Pull Requests (Read & Write), Contents (Read), Checks (Read & Write, for the pass/fail gate)
- Subscribe to: Pull request events
- Save your **App ID**, **Webhook Secret**, and download your **Private Key** (.pem)
- Install the app on your repo

**4. Configure `.env`** (copy `.env.example`)
```env
GITHUB_APP_ID=your_app_id
GITHUB_PRIVATE_KEY_PATH=private-key.pem
GITHUB_WEBHOOK_SECRET=your_secret
OLLAMA_BASE_URL=http://localhost:11434
OLLAMA_MODEL=qwen2.5-coder:7b
```

**5. Run** (3 terminals)
```bash
ollama serve                           # Terminal 1
uvicorn main:app --reload --port 8000  # Terminal 2
ngrok http 8000                        # Terminal 3
```
Set your GitHub App Webhook URL to `https://your-ngrok-url.ngrok-free.dev/webhook`

**6. Test**: open a pull request on a repository the app is installed on.

The server verifies every webhook with HMAC-SHA256 and refuses all of them if no
secret is set. Never commit `.env` or `private-key.pem`; both are in `.gitignore`.

#!/bin/zsh
# Double-click to start the travel search app. It opens in your browser.
# To stop it: close this Terminal window (or press Ctrl+C in it).
cd "$HOME/turbopuffer-travel-search" || { echo "Project folder not found."; read; exit 1; }
PORT=8501
URL="http://localhost:$PORT"

# Already running? Just open the browser.
if curl -s -m 2 "$URL/_stcore/health" | grep -q ok; then
  echo "The app is already running. Opening $URL"
  open "$URL"
  exit 0
fi

echo "Starting travel search... your browser will open in a few seconds."
echo "To stop the app, close this window."
# headless = skip Streamlit's first-run email question; we open the browser ourselves.
"$HOME/.local/bin/uv" run streamlit run app.py --server.headless true --server.port $PORT &
APP_PID=$!
trap 'kill $APP_PID 2>/dev/null' EXIT INT TERM HUP
for i in {1..30}; do
  curl -s -m 1 "$URL/_stcore/health" | grep -q ok && { open "$URL"; break; }
  sleep 1
done
wait $APP_PID

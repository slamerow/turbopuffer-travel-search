#!/bin/zsh
# Double-click to start the itinerary agent demo (Composio + Google Docs). Opens in your browser.
# To stop it: close this Terminal window (or press Ctrl+C in it).
cd "$HOME/turbopuffer-travel-search" || { echo "Project folder not found."; read; exit 1; }
PORT=8502
URL="http://localhost:$PORT"

if curl -s -m 2 "$URL/_stcore/health" | grep -q ok; then
  echo "The itinerary app is already running. Opening $URL"
  open "$URL"
  exit 0
fi

echo "Starting the itinerary agent... your browser will open in a few seconds."
echo "To stop the app, close this window."
"$HOME/.local/bin/uv" run streamlit run itinerary/app.py --server.headless true --server.port $PORT &
APP_PID=$!
trap 'kill $APP_PID 2>/dev/null' EXIT INT TERM HUP
for i in {1..60}; do
  curl -s -m 1 "$URL/_stcore/health" | grep -q ok && { open "$URL"; break; }
  sleep 1
done
wait $APP_PID

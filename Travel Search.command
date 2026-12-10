#!/bin/zsh
# Double-click to start the travel search app. It opens in your browser.
# To stop it: close this Terminal window (or press Ctrl+C in it).
cd "$HOME/turbopuffer-travel-search" || { echo "Project folder not found."; read; exit 1; }
echo "Starting travel search... your browser will open in a few seconds."
echo "To stop the app, close this window."
exec "$HOME/.local/bin/uv" run streamlit run app.py

#!/bin/bash

echo "=================================="
echo "  Starting Services..."
echo "=================================="

echo "Checking for existing services..."

# Kill any process on port 8000
PID=$(lsof -ti:8000 2>/dev/null)
if [ -n "$PID" ]; then
    kill -9 $PID 2>/dev/null
fi

echo "Existing services stopped."

# 创建并激活虚拟环境
if [ ! -d ".venv" ]; then
    echo "Creating virtual environment..."
    python3 -m venv .venv
fi
source .venv/bin/activate

pip install -r requirements.txt -q

echo "Starting backend..."
nohup python3 -m uvicorn api.main:app --host 0.0.0.0 --port 80 --reload > .backend.log 2>&1 &
BACKEND_PID=$!
echo $BACKEND_PID > .backend.pid

sleep 3

echo ""
echo "Services started! (PID: $BACKEND_PID)"
echo "  Backend API:  http://localhost:80"
echo "  API Docs:     http://localhost:80/docs"
echo "  Data Manager: http://localhost:80/app"
echo "  Chat Agent:   http://localhost:80/app/chat.html"
echo "  Atlas Map:    http://localhost:80/atlas/histoAtlas.html?file=route_demo"
echo ""
echo "Stop:  kill \$(cat .backend.pid)"
echo "Log:   tail -f .backend.log"

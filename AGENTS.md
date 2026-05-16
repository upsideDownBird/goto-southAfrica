# 川西旅游图谱

## Overview

基于本体论思想构建的川西地区旅游路线图谱系统，通过LLM理解用户自然语言需求，在图谱中进行结构化查询，为用户推荐个性化旅游路线。

## Project Structure

| Path | Type | Purpose |
|------|------|---------|
| `data/` | dir | 本体定义、城镇/景点/道路数据（JSON） |
| `src/l1/` | dir | L1数据层，负责图谱数据加载与基础查询 |
| `src/l2/` | dir | L2计算引擎层，路径搜索、环线规划、评分 |
| `api/` | dir | FastAPI后端API服务 |
| `frontend/` | dir | Vue.js + Element Plus前端界面 |
| `tests/` | dir | pytest单元测试 |
| `examples/` | dir | 演示脚本 |

## Quick Reference

### Languages and Tooling

- Languages: Python 3.12, JavaScript (Vue.js)
- LSPs: pyright

### Commands

```bash
./start.sh                           # 一键启动前后端服务
python3 -m uvicorn api.main:app --host 0.0.0.0 --port 8000 --reload  # 启动后端API
python3 -m http.server 3000 --directory frontend  # 启动前端服务
python examples/demo.py              # 运行演示
python -m pytest tests/ -v           # 运行测试
```

### Environment

- Copy `.env.example` → `.env` for local development
- Required vars: `LLM_API_BASE`, `LLM_API_KEY`, `LLM_MODEL`

## Progressive Disclosure

Read relevant docs before starting:
| Topic | Location |
|-------|----------|
| 详细设计 | `design.md` |
| API端点 | `api/main.py` |
| 约束类型 | `README.md` (约束类型章节) |
| 评分体系 | `README.md` (算法设计章节) |

## Universal Rules

1. Run `python -m pytest tests/ -v` before commits
2. Keep PRs focused on a single concern
3. 更新 `data/` 目录的JSON文件时，确保 `name_index.json` 同步更新

## Code Quality

Formatting and linting are handled by automated tools:

- `pyright` — Python类型检查

Run before committing. Don't manually check style—let tools do it.

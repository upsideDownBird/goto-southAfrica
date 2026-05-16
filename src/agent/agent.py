"""TravelAgent 主类 — 基于 Function Calling 的交互式路线规划 Agent"""

import json
import logging
import os
import time
from pathlib import Path
from typing import Optional

import httpx
from dotenv import load_dotenv

from ..l1.data_layer import DataLayer
from ..l2.engine import RouteEngine
from .conversation import ConversationState, Phase
from .prompts import TOOLS, build_system_prompt
from .tools import AgentTools

# 配置日志格式
logger = logging.getLogger("agent")
logger.setLevel(logging.DEBUG)
logger.propagate = False
if not logger.handlers:
    handler = logging.StreamHandler()
    handler.setFormatter(logging.Formatter(
        "%(asctime)s │ %(message)s",
        datefmt="%H:%M:%S",
    ))
    logger.addHandler(handler)


class TravelAgent:
    """交互式旅游路线规划 Agent

    通过 LLM function calling 与用户对话，自主决定调用工具收集信息、
    规划路线、展示方案，支持多轮迭代优化。
    """

    MAX_TOOL_ROUNDS = 10

    def __init__(
        self,
        data_dir: str,
        api_base: Optional[str] = None,
        api_key: Optional[str] = None,
        model: Optional[str] = None,
    ):
        # 数据层 + 引擎
        self.data_layer = DataLayer(data_dir)
        self.engine = RouteEngine(self.data_layer)
        self.tools = AgentTools(self.data_layer, self.engine)

        # 对话状态
        self.state = ConversationState()

        # LLM 配置
        load_dotenv(Path(__file__).resolve().parents[2] / ".env")
        self.api_base = (api_base or os.environ.get("LLM_API_BASE", "")).rstrip("/")
        self.api_key = api_key or os.environ.get("LLM_API_KEY", "")
        self.model = model or os.environ.get("LLM_MODEL", "gpt-4o-mini")

        if not self.api_base:
            raise ValueError(
                "LLM API base URL 未配置。"
                "请设置环境变量 LLM_API_BASE 或在构造时传入 api_base 参数。"
            )

    def chat(self, user_message: str, travel_context: str = None) -> str:
        """主入口：接收用户消息，返回 Agent 回复

        实现 function calling 循环：
        1. 用户消息加入历史
        2. 调用 LLM（带 tools 定义）
        3. 如果 LLM 返回 tool_calls → 执行工具 → 结果加回历史 → 继续循环
        4. 如果 LLM 返回文本回复 → 结束循环，返回回复
        """
        logger.info("━" * 60)
        logger.info("📩 用户消息: %s", user_message)
        logger.info("━" * 60)

        # 保留上一轮路线数据，直到新一轮规划覆盖它

        # 如果有行程上下文，将其添加到用户消息前面
        if travel_context:
            enhanced_message = f"[当前行程安排]\n{travel_context}\n\n[用户请求]\n{user_message}"
        else:
            enhanced_message = user_message

        self.state.messages.append({"role": "user", "content": enhanced_message})

        for round_idx in range(1, self.MAX_TOOL_ROUNDS + 1):
            logger.info("")
            logger.info("── 第 %d 轮 LLM 调用 ──", round_idx)

            try:
                t0 = time.time()
                response = self._call_llm()
                elapsed = time.time() - t0
                message = self._extract_message(response)
            except ConnectionError as e:
                logger.error("  ❌ LLM 调用失败: %s", e)
                return f"抱歉，LLM 服务出现问题：{str(e)}"

            # LLM 返回了工具调用
            if message.get("tool_calls"):
                usage = response.get("usage", {})
                logger.info("⚡ LLM 返回 %d 个工具调用 (耗时 %.1fs, tokens: %s)",
                            len(message["tool_calls"]), elapsed,
                            f"in={usage.get('prompt_tokens','?')}, out={usage.get('completion_tokens','?')}")

                self.state.messages.append(message)

                for tool_call in message["tool_calls"]:
                    try:
                        func = tool_call.get("function", {})
                        func_name = func.get("name", "unknown")
                        args_raw = func.get("arguments", "{}")
                    except (AttributeError, TypeError):
                        logger.error("  ❌ tool_call 结构异常: %s", repr(tool_call)[:200])
                        continue

                    # arguments 可能是 str 也可能已经是 dict
                    if isinstance(args_raw, dict):
                        args_str = json.dumps(args_raw, ensure_ascii=False)
                    else:
                        args_str = str(args_raw)
                    logger.info("  🔧 调用工具: %s(%s)", func_name, args_str[:200])

                    t1 = time.time()
                    try:
                        result = self._execute_tool(tool_call)
                    except Exception as tool_err:
                        logger.error("  ❌ 工具执行异常: %s", tool_err, exc_info=True)
                        result = {"error": f"工具执行异常: {str(tool_err)}"}
                    tool_elapsed = time.time() - t1

                    # 日志：工具结果摘要
                    result_summary = self._summarize_tool_result(func_name, result)
                    logger.info("  ✅ 工具返回 (%.1fs): %s", tool_elapsed, result_summary)

                    self.state.messages.append({
                        "role": "tool",
                        "tool_call_id": tool_call.get("id", ""),
                        "content": json.dumps(result, ensure_ascii=False),
                    })
                continue

            # LLM 返回了文本回复
            usage = response.get("usage", {})
            reply = message.get("content", "")
            logger.info("💬 LLM 回复 (耗时 %.1fs, tokens: %s)", elapsed,
                        f"in={usage.get('prompt_tokens','?')}, out={usage.get('completion_tokens','?')}")
            logger.info("  回复内容: %s", reply[:300] + ("..." if len(reply) > 300 else ""))
            logger.info("━" * 60)

            self.state.messages.append({"role": "assistant", "content": reply})
            return reply

        logger.warning("⚠ 达到最大工具调用轮数 (%d)，强制结束", self.MAX_TOOL_ROUNDS)
        return "抱歉，处理过程中出现了问题。请尝试简化你的需求重新描述。"

    def _summarize_tool_result(self, tool_name: str, result: dict) -> str:
        """生成工具结果的简短摘要用于日志"""
        if "error" in result:
            return f"错误: {result['error']}"
        if tool_name == "search_places":
            names = [r.get("name", "?") for r in result.get("results", [])]
            return f"找到 {len(names)} 个: {', '.join(names[:5])}"
        if tool_name == "get_place_info":
            return f"{result.get('name', '?')} (海拔{result.get('altitude', '?')}m)"
        if tool_name == "search_spots":
            names = [r.get("name", "?") for r in result.get("results", [])]
            return f"找到 {len(names)} 个景点: {', '.join(names[:5])}"
        if tool_name == "plan_route":
            if "routes" in result:
                routes = result["routes"]
                summaries = [f"评分{r['total_score']}, {r['total_hours']}h, {r['total_km']}km"
                             for r in routes[:3]]
                return f"规划成功 {len(routes)} 条路线: {'; '.join(summaries)}"
            return "规划失败"
        return json.dumps(result, ensure_ascii=False)[:150]

    def reset(self):
        """重置对话状态"""
        self.state = ConversationState()

    def get_state(self) -> dict:
        """获取当前状态摘要"""
        return self.state.get_summary()

    def get_last_route(self) -> list:
        """获取最近一次规划的路线数据"""
        return self.state.last_route_data

    def _extract_message(self, response: dict) -> dict:
        """安全提取 LLM 响应中的 message，对非标准响应格式提供详细诊断"""
        if not isinstance(response, dict):
            raise ConnectionError(
                f"LLM API 返回了非字典类型 ({type(response).__name__}): "
                f"{repr(response)[:200]}"
            )

        choices = response.get("choices")
        if not choices:
            # 可能是 Qwen thinking 模式的非标准响应
            logger.error("  ❌ 响应缺少 choices | 完整响应: %s",
                         json.dumps(response, ensure_ascii=False)[:500])
            raise ConnectionError(
                f"LLM API 响应缺少 choices 字段: "
                f"{json.dumps(response, ensure_ascii=False)[:200]}"
            )

        if not isinstance(choices, list) or not choices:
            logger.error("  ❌ choices 格式异常: %s", repr(choices)[:300])
            raise ConnectionError(
                f"LLM API 响应 choices 格式异常: {repr(choices)[:200]}"
            )

        first = choices[0]
        if not isinstance(first, dict):
            logger.error("  ❌ choices[0] 非字典: %s", repr(first)[:300])
            raise ConnectionError(
                f"LLM API 响应 choices[0] 格式异常: {repr(first)[:200]}"
            )

        msg = first.get("message")
        if not msg or not isinstance(msg, dict):
            logger.error("  ❌ choices[0] 缺少 message: %s",
                         json.dumps(first, ensure_ascii=False)[:300])
            raise ConnectionError(
                f"LLM API 响应缺少 message 字段: "
                f"{json.dumps(first, ensure_ascii=False)[:200]}"
            )

        return msg

    def _call_llm(self) -> dict:
        """调用 LLM API"""
        url = f"{self.api_base}/chat/completions"
        headers = {"Content-Type": "application/json"}
        if self.api_key:
            headers["Authorization"] = f"Bearer {self.api_key}"

        system_prompt = build_system_prompt(self.state.get_summary())
        messages = [{"role": "system", "content": system_prompt}] + self.state.messages

        payload = {
            "model": self.model,
            "messages": messages,
            "tools": TOOLS,
            "tool_choice": "auto",
            "temperature": 0.3,
        }

        logger.info("  📤 发送请求 → %s (model=%s, messages=%d)",
                     self.api_base, self.model, len(messages))

        try:
            with httpx.Client(timeout=1800) as client:
                resp = client.post(url, json=payload, headers=headers)
                resp.raise_for_status()
        except httpx.HTTPStatusError as e:
            logger.error("  ❌ LLM API HTTP 错误 %d: %s", e.response.status_code, e.response.text[:200])
            raise ConnectionError(
                f"LLM API 请求失败 (HTTP {e.response.status_code}): "
                f"{e.response.text[:200]}"
            ) from e
        except httpx.RequestError as e:
            logger.error("  ❌ 无法连接 LLM API (%s)", self.api_base)
            raise ConnectionError(
                f"无法连接到 LLM API ({self.api_base})，请检查配置。"
            ) from e

        try:
            data = resp.json()
        except Exception as e:
            logger.error("  ❌ LLM API 响应不是有效 JSON: %s", resp.text[:300])
            raise ConnectionError(
                f"LLM API 返回了无效的 JSON 响应: {resp.text[:200]}"
            ) from e

        # 检查响应结构
        if "choices" not in data:
            logger.error("  ❌ LLM API 响应缺少 choices 字段: %s", json.dumps(data, ensure_ascii=False)[:300])
            raise ConnectionError(
                f"LLM API 响应格式异常（缺少 choices）: {json.dumps(data, ensure_ascii=False)[:200]}"
            )

        # 额外校验 choices[0].message 结构
        choices = data.get("choices", [])
        if isinstance(choices, list) and choices:
            first = choices[0]
            if not isinstance(first, dict) or "message" not in first:
                logger.error("  ❌ choices[0] 结构异常: %s", json.dumps(first, ensure_ascii=False)[:300] if isinstance(first, (dict, list)) else repr(first)[:300])

        logger.debug("  📥 LLM 响应: %s", json.dumps(data, ensure_ascii=False)[:1000])

        return data

    def _execute_tool(self, tool_call: dict) -> dict:
        """执行工具调用"""
        func_info = tool_call.get("function", {})
        func_name = func_info.get("name", "unknown")
        raw_args = func_info.get("arguments", "{}")
        try:
            if isinstance(raw_args, dict):
                args = raw_args
            else:
                args = json.loads(str(raw_args).strip())
        except (json.JSONDecodeError, TypeError) as e:
            logger.error("  ❌ 工具参数解析失败: %s | raw=%s", e, repr(raw_args)[:300])
            return {"error": f"无法解析工具参数: {repr(raw_args)[:200]}"}

        tool_map = {
            "search_places": self._tool_search_places,
            "get_place_info": self._tool_get_place_info,
            "search_spots": self._tool_search_spots,
            "plan_route": self._tool_plan_route,
        }

        handler = tool_map.get(func_name)
        if not handler:
            return {"error": f"未知工具: {func_name}"}

        return handler(args)

    def _tool_search_places(self, args: dict) -> dict:
        keyword = args.get("keyword", "")
        results = self.tools.search_places(keyword)
        self.state.update_from_search("search_places", results)
        return {"results": results}

    def _tool_get_place_info(self, args: dict) -> dict:
        place_id = args.get("place_id", "")
        return self.tools.get_place_info(place_id)

    def _tool_search_spots(self, args: dict) -> dict:
        results = self.tools.search_spots(
            category=args.get("category"),
            altitude_risk=args.get("altitude_risk"),
        )
        return {"results": results}

    def _tool_plan_route(self, args: dict) -> dict:
        self.state.update_from_plan(args)
        self.state.phase = Phase.PLANNING

        result = self.tools.plan_route(
            start=args.get("start", ""),
            end=args.get("end"),
            days=args.get("days"),
            preference=args.get("preference", "scenic"),
            must_include_categories=args.get("must_include_categories"),
            altitude_risk=args.get("altitude_risk"),
            road_grade=args.get("road_grade"),
        )

        if "routes" in result:
            self.state.phase = Phase.PRESENTING
            self.state.last_route_data = result["routes"]
        else:
            self.state.phase = Phase.ITERATING

        return result

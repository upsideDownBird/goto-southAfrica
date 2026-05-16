"""川西旅游图谱演示脚本"""

import sys
import os

# 添加项目根目录到Python路径
sys.path.insert(0, os.path.join(os.path.dirname(__file__), '..'))

from src.l1 import DataLayer
from src.l2 import RouteEngine, QueryRequest, Preference, NaturalLanguageParser


def main():
    """主演示函数"""
    # 初始化数据层和引擎
    data_dir = os.path.join(os.path.dirname(__file__), '..', 'data')
    data_layer = DataLayer(data_dir)
    engine = RouteEngine(data_layer)

    print("=" * 60)
    print("川西旅游图谱 - 路线规划演示")
    print("=" * 60)

    # 演示1: 路径规划
    print("\n【演示1】从成都到康定的路径规划")
    print("-" * 40)
    request = QueryRequest(
        start='place_chengdu',
        end='place_kangding',
        preference=Preference.SCENIC
    )
    results = engine.query(request)
    for i, result in enumerate(results[:3], 1):
        print(f"\n路线 {i}:")
        print(f"  评分: {result.total_score}")
        print(f"  时长: {result.total_hours:.1f} 小时")
        print(f"  距离: {result.total_km:.1f} 公里")
        print(f"  摘要: {result.summary}")
        print(f"  景点: {', '.join(result.included_spots) if result.included_spots else '无'}")

    # 演示2: 环线规划
    print("\n\n【演示2】3天环线规划（成都出发，风景优先）")
    print("-" * 40)
    request = QueryRequest(
        start='place_chengdu',
        days=3,
        preference=Preference.SCENIC
    )
    results = engine.query(request)
    for i, result in enumerate(results[:2], 1):
        print(f"\n环线 {i}:")
        print(f"  评分: {result.total_score}")
        print(f"  时长: {result.total_hours:.1f} 小时")
        print(f"  距离: {result.total_km:.1f} 公里")
        print(f"  摘要: {result.summary}")
        print(f"  景点: {', '.join(result.included_spots)}")
        print(f"  最高风险: {result.max_altitude_risk}")
        print(f"  每日行程:")
        for plan in result.daily_plans:
            print(f"    第{plan.day}天: {plan.hours:.1f}小时, "
                  f"{plan.km:.1f}公里, 住宿: {plan.overnight_place}")
            if plan.spots_visited:
                print(f"      景点: {', '.join(plan.spots_visited)}")

    # 演示3: 带约束的环线规划
    print("\n\n【演示3】3天环线规划（要有草原，舒适优先）")
    print("-" * 40)
    request = QueryRequest(
        start='place_chengdu',
        days=3,
        preference=Preference.COMFORT,
        must_include={'category': ['草原']}
    )
    results = engine.query(request)
    for i, result in enumerate(results[:2], 1):
        print(f"\n环线 {i}:")
        print(f"  评分: {result.total_score}")
        print(f"  时长: {result.total_hours:.1f} 小时")
        print(f"  距离: {result.total_km:.1f} 公里")
        print(f"  摘要: {result.summary}")
        print(f"  景点: {', '.join(result.included_spots)}")

    # 演示4: 附近搜索
    print("\n\n【演示4】从康定出发，8小时内可达的景点")
    print("-" * 40)
    request = QueryRequest(
        start='place_kangding',
        preference=Preference.SCENIC,
        constraints={'max_hours': 8}
    )
    results = engine.query(request)
    for i, result in enumerate(results[:5], 1):
        print(f"\n{i}. {result.included_spots[0] if result.included_spots else '未知'}")
        print(f"   时长: {result.total_hours:.1f} 小时")
        print(f"   距离: {result.total_km:.1f} 公里")
        print(f"   摘要: {result.summary}")

    # 演示5: 自然语言查询
    print("\n\n【演示5】自然语言查询（需在 .env 文件中配置 LLM API）")
    print("-" * 40)
    try:
        parser = NaturalLanguageParser(data_layer)
        nl_queries = [
            "从成都到康定",
            "3天环线从成都出发，风景优先",
            "从成都出发3天，舒适优先，要有草原",
            "从康定出发，8小时内",
            "从成都去稻城，海拔不要太高",
        ]
        for query in nl_queries:
            print(f"\n  输入: {query}")
            try:
                request = parser.parse(query)
                print(f"  解析: start={request.start}, end={request.end}, "
                      f"days={request.days}, preference={request.preference.value}")
                print(f"        must_include={request.must_include}, "
                      f"constraints={request.constraints}")
                results = engine.query(request)
                if results:
                    top = results[0]
                    print(f"  推荐: 评分{top.total_score}, "
                          f"{top.total_hours:.1f}小时, {top.total_km:.1f}公里")
                    print(f"        {top.summary}")
            except Exception as e:
                print(f"  错误: {e}")
    except ValueError as e:
        print(f"  跳过: {e}")

    print("\n" + "=" * 60)
    print("演示完成!")
    print("=" * 60)


if __name__ == '__main__':
    main()

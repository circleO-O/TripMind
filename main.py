"""CLI：python main.py "需求一句話" [-i]   （-i 進入多輪修改）"""
import argparse
import sys

from tripmind.export import to_markdown
from tripmind.llm import LLM
from tripmind.pipeline import plan_trip, revise_trip


def show_trace(state, start=0):
    for e in state.trace[start:]:
        print(f"  [{e['t']:>5}s] {e['agent']}: {e['msg']}")


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("request")
    ap.add_argument("-i", "--interactive", action="store_true", help="規劃後可繼續輸入修改指令")
    ap.add_argument("-o", "--output", help="另存 Markdown 檔")
    a = ap.parse_args()

    llm = LLM()
    print(f"LLM：{llm.provider or '無（規則式離線模式）'}\n--- Agent 執行紀錄 ---")
    state = plan_trip(a.request, llm)
    show_trace(state)
    if state.questions:
        print("\n需要追問：", *state.questions, sep="\n- ")
        sys.exit(1)
    print("\n" + to_markdown(state))
    while a.interactive:
        try:
            text = input("修改> ").strip()
        except EOFError:
            break
        if not text:
            break
        n = len(state.trace)
        print(revise_trip(state, text, llm))
        show_trace(state, n)
        print("\n" + to_markdown(state))
    if a.output:
        open(a.output, "w", encoding="utf-8").write(to_markdown(state))


if __name__ == "__main__":
    main()

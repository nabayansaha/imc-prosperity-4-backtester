import sys
from argparse import ArgumentParser
from pathlib import Path
from typing import Any, Optional

import orjson


def parse_prices(activities_log: str, output_dir: Path, round_day: str) -> None:
    output_file = output_dir / f"prices_{round_day}.csv"

    print(f"Writing prices data to {output_file}")
    with output_file.open("w+", encoding="utf-8") as f:
        f.write(activities_log.rstrip("\n") + "\n")


def best_prices(activities_log: str) -> dict[tuple[int, str], tuple[Optional[float], Optional[float]]]:
    lines = activities_log.splitlines()
    index = {name: i for i, name in enumerate(lines[0].split(";"))}

    best: dict[tuple[int, str], tuple[Optional[float], Optional[float]]] = {}
    for line in lines[1:]:
        columns = line.split(";")
        bid = columns[index["bid_price_1"]]
        ask = columns[index["ask_price_1"]]
        best[(int(columns[index["timestamp"]]), columns[index["product"]])] = (
            float(bid) if bid != "" else None,
            float(ask) if ask != "" else None,
        )

    return best


def is_taker_fill(trade: dict[str, Any], best: dict[tuple[int, str], tuple[Optional[float], Optional[float]]]) -> bool:
    """Whether a SUBMISSION trade crossed the order book that was visible at its timestamp."""
    best_bid, best_ask = best.get((int(trade["timestamp"]), trade["symbol"]), (None, None))
    price = float(trade["price"])
    if trade["buyer"] == "SUBMISSION":
        return best_ask is not None and price >= best_ask
    return best_bid is not None and price <= best_bid


def parse_trades(
    trades: list[dict[str, Any]],
    best: dict[tuple[int, str], tuple[Optional[float], Optional[float]]],
    output_dir: Path,
    round_day: str,
) -> None:
    output_file = output_dir / f"trades_{round_day}.csv"

    # Fills of the submission that produced the log need care, or a backtest of the same algorithm
    # on this data counts them twice:
    # - taker fills (the submission crossed the visible book) are dropped: the prices file already
    #   contains that liquidity, so the backtester fills the order again from the book.
    # - maker fills (another participant traded against the submission's resting order) are kept as
    #   market trades with the SUBMISSION side left blank: they are the only record of that flow.
    market_trades = []
    dropped = 0
    for t in trades:
        if "SUBMISSION" in (t["buyer"], t["seller"]):
            if is_taker_fill(t, best):
                dropped += 1
                continue

            t = {
                **t,
                "buyer": "" if t["buyer"] == "SUBMISSION" else t["buyer"],
                "seller": "" if t["seller"] == "SUBMISSION" else t["seller"],
            }

        market_trades.append(t)

    print(f"Writing trades data to {output_file} (dropped {dropped} SUBMISSION taker fills)")
    with output_file.open("w+", encoding="utf-8") as f:
        f.write("timestamp;buyer;seller;symbol;currency;price;quantity\n")

        for t in market_trades:
            row = ";".join(
                [
                    str(t["timestamp"]),
                    t["buyer"],
                    t["seller"],
                    t["symbol"],
                    t["currency"],
                    str(t["price"]),
                    str(t["quantity"]),
                ]
            )

            f.write(row + "\n")


def read_submission_log(logs: str) -> tuple[str, list[dict[str, Any]]]:
    """Returns the activities log and trade history of a submission log.

    Prosperity 4 logs are a single JSON object with "activitiesLog" and "tradeHistory" keys.
    Older logs are plain text with "Sandbox logs:", "Activities log:" and "Trade History:" sections.
    """
    if logs.lstrip().startswith("{"):
        data = orjson.loads(logs)
        return data["activitiesLog"], data["tradeHistory"]

    sections = {}
    for block in logs.split("\n\n"):
        block = block.strip()
        if len(block) == 0:
            continue

        newline_idx = block.index("\n")
        category = block[: newline_idx - 1]
        content = block[newline_idx + 1 :]

        sections[category] = content

    return sections["Activities log"], orjson.loads(sections["Trade History"])


def main() -> None:
    parser = ArgumentParser(
        description="Save prices and trades data in submission logs to prosperity4bt's resources module.",
    )
    parser.add_argument("file", type=str, help="path to the log file")
    parser.add_argument("round", type=int, help="round the logs belong to")
    parser.add_argument("day", type=int, help="day the logs belong to")

    args = parser.parse_args()

    file = Path(args.file).expanduser().resolve()
    if not file.is_file():
        print(f"Error: {file} is not a file")
        sys.exit(1)

    activities_log, trade_history = read_submission_log(file.read_text(encoding="utf-8"))

    output_dir = Path(__file__).parent / "resources" / f"round{args.round}"
    if not output_dir.is_dir():
        output_dir.mkdir(parents=True)

    round_day = f"round_{args.round}_day_{args.day}"

    parse_prices(activities_log, output_dir, round_day)
    parse_trades(trade_history, best_prices(activities_log), output_dir, round_day)


if __name__ == "__main__":
    main()

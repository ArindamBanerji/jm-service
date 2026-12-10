"""Daily stock and supplier ledger for the C21 parts scenario."""

from __future__ import annotations

from collections import defaultdict
from dataclasses import dataclass, field

from .replay import Row

PAR = 12
UNIT_COST = 1.0  # Synthetic USD per unit; C21 has no cost or SKU catalog.
HORIZON = 90
TARGET = {"reduce_stock": 6, "hold_stock": PAR, "increase_stock": 18}


@dataclass
class Item:
    on_hand: int = PAR
    in_transit: int = 0
    last_demand: int | None = None
    observations: list[tuple[int, bool]] = field(default_factory=list)


class Inventory:
    def __init__(self, categories: list[str]):
        self.items = {category: Item() for category in categories}
        self.arrivals: dict[int, list[tuple[str, int]]] = defaultdict(list)
        self.day = -1
        self.daily: list[Row] = []
        self.opening = PAR * len(categories)
        self.ordered = 0
        self.issued = 0

    def advance(self, day: int) -> None:
        if day < self.day:
            raise ValueError("Inventory clock went backwards")
        while self.day < day:
            if self.day >= 0:
                self.close_day()
            self.day += 1
            for category, quantity in self.arrivals.pop(self.day, []):
                item = self.items[category]
                item.on_hand += quantity
                item.in_transit -= quantity
            self.daily.append(dict(day=self.day, demand=0, filled=0, ordered=0))

    def close_day(self) -> None:
        inactive = sum(
            item.on_hand
            for item in self.items.values()
            if self.day >= HORIZON - 1
            and (item.last_demand is None or self.day - item.last_demand >= HORIZON)
        )
        on_hand = sum(item.on_hand for item in self.items.values())
        transit = sum(item.in_transit for item in self.items.values())
        total = self.opening + self.ordered - self.issued
        if on_hand + transit != total:
            raise ArithmeticError("Physical stock differs from purchases less issues")
        today = self.daily[-1]
        today.update(
            dead_units=inactive,
            active_units=on_hand - inactive,
            in_transit=transit,
            total_units=total,
            dead_stock_usd=inactive * UNIT_COST,
            stockout_day=int(today["demand"] > today["filled"]),
        )

    def order_and_issue(
        self, category: str, action: str, demand: int, lead: int, *, fixed: bool = False
    ) -> None:
        item = self.items[category]
        target = PAR if fixed else TARGET[action]
        quantity = max(0, target - item.on_hand - item.in_transit)
        if quantity:
            self.arrivals[self.day + lead].append((category, quantity))
        item.in_transit += quantity
        filled = min(item.on_hand, demand)
        item.on_hand -= filled
        if demand:
            item.last_demand = self.day
            item.observations.append((self.day, filled == demand))
        self.ordered += quantity
        self.issued += filled
        today = self.daily[-1]
        today["ordered"] += quantity
        today["demand"] += demand
        today["filled"] += filled

    def first_service(self, category: str, start_day: int, end_day: int) -> bool | None:
        """First realized demand for this item after the executed order's lead time."""
        return next(
            (
                ok
                for day, ok in self.items[category].observations
                if start_day <= day <= end_day
            ),
            None,
        )

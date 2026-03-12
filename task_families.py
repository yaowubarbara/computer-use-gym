"""
Computer Use Gym — Task Families

Parameterized task generators that produce unique episodes on each sample.
Each family defines: setup data, instruction template, verifier, and difficulty knobs.

Usage:
    family = OrderPaymentFamily(n_orders=5, payment_method="random", distractor_ratio=0.6)
    episode = family.sample()
    # episode.setup_data  → POST to /api/setup
    # episode.instruction → natural language task for the agent
    # episode.verify(state) → binary PASS/FAIL
"""

import random
import string
from dataclasses import dataclass, field
from typing import Callable, Optional


# ===== Episode (single sampled task instance) =====

@dataclass
class Episode:
    family: str
    instruction: str
    setup_data: dict
    verify: Callable[[dict], bool]
    difficulty: dict = field(default_factory=dict)
    metadata: dict = field(default_factory=dict)


# ===== Helpers =====

def _random_customer():
    first = random.choice(["Alice", "Bob", "Carol", "Dave", "Eve", "Frank", "Grace", "Hank", "Ivy", "Jack"])
    last = random.choice(["Smith", "Johnson", "Williams", "Brown", "Jones", "Garcia", "Miller", "Davis", "Wilson", "Moore"])
    return f"{first} {last}"

def _random_product():
    adj = random.choice(["Pro", "Ultra", "Lite", "Max", "Mini", "Plus", "Air", "Elite"])
    noun = random.choice(["Laptop", "Monitor", "Keyboard", "Mouse", "Headset", "Tablet", "Phone", "Camera"])
    return f"{noun} {adj}"

def _random_price():
    return round(random.uniform(29.99, 2999.99), 2)

def _random_order_id():
    return f"ORD-{random.randint(10000, 99999)}"

def _make_order(status="created", **overrides):
    order = {
        "id": _random_order_id(),
        "customer": _random_customer(),
        "product": _random_product(),
        "quantity": random.randint(1, 10),
        "price": _random_price(),
        "status": status,
        "payment_method": None,
        "carrier": None,
    }
    order.update(overrides)
    return order


# ===== Task Family Base =====

class TaskFamily:
    """Base class for parameterized task families."""

    name: str = "base"
    description: str = ""

    def __init__(self, **knobs):
        self.knobs = knobs

    def sample(self) -> Episode:
        raise NotImplementedError

    def difficulty_summary(self) -> dict:
        return self.knobs


# ===== Family 1: Order Payment =====

class OrderPaymentFamily(TaskFamily):
    """Pay a specific order. Difficulty: number of distractors, payment method."""

    name = "order_payment"
    description = "Select and pay a specific order from a table"

    def __init__(self, n_orders=1, payment_method="Credit Card", distractor_ratio=0.0,
                 amount_filter=None, scroll_required=False):
        super().__init__(
            n_orders=n_orders,
            payment_method=payment_method,
            distractor_ratio=distractor_ratio,
            amount_filter=amount_filter,
            scroll_required=scroll_required,
        )
        self.n_orders = n_orders
        self.payment_method = payment_method
        self.distractor_ratio = distractor_ratio
        self.amount_filter = amount_filter
        self.scroll_required = scroll_required

    def sample(self) -> Episode:
        payment = self.payment_method if self.payment_method != "random" else \
            random.choice(["Credit Card", "Bank Transfer", "PayPal"])

        # Create target order (unpaid)
        target = _make_order(status="created", price=_random_price())
        if self.amount_filter == ">100":
            target["price"] = round(random.uniform(100.01, 2999.99), 2)

        # Create distractor orders
        orders = [target]
        n_distractors = max(0, self.n_orders - 1)
        for _ in range(n_distractors):
            if random.random() < self.distractor_ratio:
                # Distractor: already paid (can't be target)
                orders.append(_make_order(status="paid", payment_method="Credit Card"))
            else:
                # Distractor: also unpaid (ambiguity)
                d = _make_order(status="created")
                if self.amount_filter == ">100":
                    d["price"] = round(random.uniform(5.0, 99.99), 2)
                orders.append(d)

        random.shuffle(orders)

        # Build instruction
        if self.n_orders == 1:
            instruction = f"Pay the order using {payment}."
        elif self.amount_filter:
            instruction = f"Find the unpaid order with price over $100 and pay it using {payment}."
        else:
            instruction = f"Find and pay order {target['id']} (customer: {target['customer']}) using {payment}."

        target_id = target["id"]

        def verify(state):
            for o in state.get("orders", []):
                if o["id"] == target_id:
                    return o["status"] == "paid" and o.get("payment_method", "").lower() == payment.lower()
            return False

        return Episode(
            family=self.name,
            instruction=instruction,
            setup_data={"orders": orders},
            verify=verify,
            difficulty={
                "n_orders": self.n_orders,
                "payment_method": payment,
                "distractor_ratio": self.distractor_ratio,
                "amount_filter": self.amount_filter,
            },
            metadata={"target_id": target_id},
        )


# ===== Family 2: Order Shipping =====

class OrderShippingFamily(TaskFamily):
    """Ship a specific paid order. Difficulty: carrier selection, number of orders."""

    name = "order_shipping"
    description = "Select and ship a paid order with specified carrier"

    def __init__(self, n_orders=1, carrier="Standard", distractor_ratio=0.3):
        super().__init__(n_orders=n_orders, carrier=carrier, distractor_ratio=distractor_ratio)
        self.n_orders = n_orders
        self.carrier = carrier
        self.distractor_ratio = distractor_ratio

    def sample(self) -> Episode:
        carrier = self.carrier if self.carrier != "random" else \
            random.choice(["Standard", "FedEx", "UPS", "DHL"])

        target = _make_order(status="paid", payment_method="Credit Card")
        orders = [target]

        for _ in range(self.n_orders - 1):
            if random.random() < self.distractor_ratio:
                orders.append(_make_order(status="created"))  # Not yet paid
            else:
                orders.append(_make_order(status="paid", payment_method="Credit Card"))

        random.shuffle(orders)

        if self.n_orders == 1:
            instruction = f"Ship the order using {carrier}."
        else:
            instruction = f"Find paid order {target['id']} and ship it using {carrier}."

        target_id = target["id"]

        def verify(state):
            for o in state.get("orders", []):
                if o["id"] == target_id:
                    return o["status"] == "shipped" and o.get("carrier", "").lower() == carrier.lower()
            return False

        return Episode(
            family=self.name,
            instruction=instruction,
            setup_data={"orders": orders},
            verify=verify,
            difficulty={"n_orders": self.n_orders, "carrier": carrier},
        )


# ===== Family 3: Full Lifecycle =====

class OrderLifecycleFamily(TaskFamily):
    """Complete order lifecycle: create → pay → ship → deliver. Multi-phase."""

    name = "order_lifecycle"
    description = "Complete full order lifecycle from creation to delivery"

    def __init__(self, phases=("create", "pay", "ship", "deliver"),
                 payment_method="Credit Card", carrier="Standard",
                 custom_values=False):
        super().__init__(
            phases=phases,
            payment_method=payment_method,
            carrier=carrier,
            custom_values=custom_values,
        )
        self.phases = phases
        self.payment_method = payment_method
        self.carrier = carrier
        self.custom_values = custom_values

    def sample(self) -> Episode:
        payment = self.payment_method if self.payment_method != "random" else \
            random.choice(["Credit Card", "Bank Transfer", "PayPal"])
        carrier = self.carrier if self.carrier != "random" else \
            random.choice(["Standard", "FedEx", "UPS", "DHL"])

        phase_str = " → ".join(self.phases)

        if self.custom_values:
            customer = _random_customer()
            product = _random_product()
            instruction = (
                f"Complete the full order lifecycle ({phase_str}): "
                f"Create an order for {customer}, product '{product}', quantity 1, price 49.99. "
                f"Then pay with {payment}, ship with {carrier}, and mark as delivered."
            )
        else:
            instruction = (
                f"Complete the full order lifecycle ({phase_str}). "
                f"Create a new order (default values are fine), pay with {payment}, "
                f"ship with {carrier}, and mark as delivered."
            )

        def verify(state):
            for o in state.get("orders", []):
                if o["status"] == "delivered":
                    if payment.lower() in (o.get("payment_method", "") or "").lower():
                        if carrier.lower() in (o.get("carrier", "") or "").lower():
                            return True
            return False

        return Episode(
            family=self.name,
            instruction=instruction,
            setup_data={"orders": []},
            verify=verify,
            difficulty={
                "phases": len(self.phases),
                "payment_method": payment,
                "carrier": carrier,
                "custom_values": self.custom_values,
            },
        )


# ===== Family 4: Order Cancellation =====

class OrderCancellationFamily(TaskFamily):
    """Cancel a specific order. Difficulty: selecting correct order."""

    name = "order_cancellation"
    description = "Find and cancel a specific order"

    def __init__(self, n_orders=1, target_status="created"):
        super().__init__(n_orders=n_orders, target_status=target_status)
        self.n_orders = n_orders
        self.target_status = target_status

    def sample(self) -> Episode:
        target = _make_order(status=self.target_status)
        if self.target_status == "paid":
            target["payment_method"] = "Credit Card"

        orders = [target]
        for _ in range(self.n_orders - 1):
            status = random.choice(["created", "paid", "shipped"])
            o = _make_order(status=status)
            if status in ("paid", "shipped"):
                o["payment_method"] = random.choice(["Credit Card", "Bank Transfer"])
            if status == "shipped":
                o["carrier"] = random.choice(["Standard", "FedEx"])
            orders.append(o)

        random.shuffle(orders)

        if self.n_orders == 1:
            instruction = "Cancel the order."
        else:
            instruction = f"Find and cancel order {target['id']} (customer: {target['customer']})."

        target_id = target["id"]

        def verify(state):
            for o in state.get("orders", []):
                if o["id"] == target_id:
                    return o["status"] == "cancelled"
            return False

        return Episode(
            family=self.name,
            instruction=instruction,
            setup_data={"orders": orders},
            verify=verify,
            difficulty={"n_orders": self.n_orders},
        )


# ===== Family 5: Refund =====

class OrderRefundFamily(TaskFamily):
    """Refund a delivered order. Difficulty: selecting among multiple delivered."""

    name = "order_refund"
    description = "Find and refund a specific delivered order"

    def __init__(self, n_orders=1, n_delivered=1):
        super().__init__(n_orders=n_orders, n_delivered=n_delivered)
        self.n_orders = n_orders
        self.n_delivered = n_delivered

    def sample(self) -> Episode:
        target = _make_order(status="delivered", payment_method="Credit Card", carrier="Standard")
        orders = [target]

        for i in range(self.n_delivered - 1):
            orders.append(_make_order(status="delivered", payment_method="Credit Card", carrier="FedEx"))

        for _ in range(self.n_orders - self.n_delivered):
            orders.append(_make_order(status=random.choice(["created", "paid", "shipped"])))

        random.shuffle(orders)

        if self.n_orders == 1:
            instruction = "Refund the delivered order."
        else:
            instruction = f"Find delivered order {target['id']} (customer: {target['customer']}) and refund it."

        target_id = target["id"]

        def verify(state):
            for o in state.get("orders", []):
                if o["id"] == target_id:
                    return o["status"] == "refunded"
            return False

        return Episode(
            family=self.name,
            instruction=instruction,
            setup_data={"orders": orders},
            verify=verify,
            difficulty={"n_orders": self.n_orders, "n_delivered": self.n_delivered},
        )


# ===== Curriculum Sampler =====

class CurriculumSampler:
    """Sample episodes across families with difficulty progression.

    Difficulty levels:
        1 (easy)   — single order, default options
        2 (medium) — non-default radio selection, 2-3 orders
        3 (hard)   — compound constraints, 4-5 orders
        4 (expert) — multi-phase, custom form values, 5+ orders
    """

    PRESETS = {
        1: [  # Easy
            OrderPaymentFamily(n_orders=1, payment_method="Credit Card"),
            OrderCancellationFamily(n_orders=1),
            OrderRefundFamily(n_orders=1),
        ],
        2: [  # Medium
            OrderPaymentFamily(n_orders=3, payment_method="random", distractor_ratio=0.3),
            OrderShippingFamily(n_orders=2, carrier="FedEx"),
            OrderCancellationFamily(n_orders=3),
            OrderRefundFamily(n_orders=2, n_delivered=1),
        ],
        3: [  # Hard
            OrderPaymentFamily(n_orders=5, payment_method="random", distractor_ratio=0.6, amount_filter=">100"),
            OrderShippingFamily(n_orders=4, carrier="random", distractor_ratio=0.5),
            OrderRefundFamily(n_orders=4, n_delivered=3),
        ],
        4: [  # Expert
            OrderLifecycleFamily(payment_method="random", carrier="random", custom_values=True),
            OrderPaymentFamily(n_orders=7, payment_method="random", distractor_ratio=0.7, amount_filter=">100"),
            OrderShippingFamily(n_orders=6, carrier="random", distractor_ratio=0.6),
        ],
    }

    def __init__(self, difficulty=None):
        self.difficulty = difficulty

    def sample(self, n=1) -> list[Episode]:
        episodes = []
        for _ in range(n):
            if self.difficulty:
                families = self.PRESETS[self.difficulty]
            else:
                level = random.choices([1, 2, 3, 4], weights=[0.2, 0.3, 0.3, 0.2])[0]
                families = self.PRESETS[level]

            family = random.choice(families)
            episodes.append(family.sample())
        return episodes

    def sample_curriculum(self, n_per_level=10) -> list[Episode]:
        """Sample a balanced curriculum across all difficulty levels."""
        episodes = []
        for level in sorted(self.PRESETS.keys()):
            sampler = CurriculumSampler(difficulty=level)
            episodes.extend(sampler.sample(n=n_per_level))
        return episodes


# ===== CLI Demo =====

if __name__ == "__main__":
    print("=" * 60)
    print("  Task Family Sampling Demo")
    print("=" * 60)

    # Sample from each family
    families = [
        ("Easy Payment", OrderPaymentFamily(n_orders=1)),
        ("Hard Payment", OrderPaymentFamily(n_orders=5, payment_method="random",
                                            distractor_ratio=0.6, amount_filter=">100")),
        ("Medium Shipping", OrderShippingFamily(n_orders=3, carrier="FedEx")),
        ("Expert Lifecycle", OrderLifecycleFamily(payment_method="random",
                                                   carrier="random", custom_values=True)),
    ]

    for label, family in families:
        ep = family.sample()
        print(f"\n[{label}] {family.name}")
        print(f"  Instruction: {ep.instruction}")
        print(f"  Orders: {len(ep.setup_data.get('orders', []))}")
        print(f"  Difficulty: {ep.difficulty}")

    # Curriculum sampling
    print(f"\n{'=' * 60}")
    print("  Curriculum Sample (5 per level × 4 levels = 20 episodes)")
    print("=" * 60)

    sampler = CurriculumSampler()
    curriculum = sampler.sample_curriculum(n_per_level=5)
    for i, ep in enumerate(curriculum):
        print(f"  [{i+1:2d}] {ep.family:20s} | {ep.instruction[:60]}")

    print(f"\n  Total: {len(curriculum)} episodes")

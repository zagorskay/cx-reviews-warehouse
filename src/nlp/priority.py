"""Правила приоритета из dwh.dir_priority_rule (первое подходящее по rule_order)."""


def load_rules(cur) -> list[tuple]:
    cur.execute("""SELECT sentiment_key, min_aspect_priority, max_rating, priority_key
                   FROM dwh.dir_priority_rule ORDER BY rule_order""")
    return cur.fetchall()


def choose_priority(rules, sentiment_key: int, aspect_priority: int, rating) -> int:
    for s, min_prio, max_rating, prio_key in rules:
        if s is not None and s != sentiment_key:
            continue
        if min_prio is not None and aspect_priority < min_prio:
            continue
        if max_rating is not None and (rating is None or rating > max_rating):
            continue
        return prio_key
    return 0

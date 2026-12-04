"""Détection déterministe de données personnelles (README §23.6)."""

import re

EMAIL = re.compile(r"[\w.+-]+@[\w-]+\.[\w.-]+\w")
PHONE = re.compile(r"(?<!\d)(?:\+33[ .-]?|0)[1-9](?:[ .-]?\d{2}){4}(?!\d)")
IBAN = re.compile(r"\b[A-Z]{2}\d{2}(?:[ ]?[A-Z0-9]{4}){2,7}(?:[ ]?[A-Z0-9]{1,3})?\b")
NIR = re.compile(r"(?<!\d)[12][ ]?\d{2}[ ]?\d{2}[ ]?\d{2}[ ]?\d{3}[ ]?\d{3}[ ]?\d{2}(?!\d)")
CARD = re.compile(r"(?<!\d)\d(?:[ -]?\d){12,18}(?!\d)")


def iban_valid(value: str) -> bool:
    value = value.replace(" ", "")
    if not 15 <= len(value) <= 34:
        return False
    rearranged = value[4:] + value[:4]
    return int("".join(str(int(c, 36)) for c in rearranged)) % 97 == 1


def luhn_valid(value: str) -> bool:
    digits = [int(c) for c in value if c.isdigit()]
    total = sum(digits[-1::-2]) + sum(sum(divmod(d * 2, 10)) for d in digits[-2::-2])
    return 13 <= len(digits) <= 19 and total % 10 == 0


def nir_valid(value: str) -> bool:
    digits = value.replace(" ", "")
    return len(digits) == 15 and 97 - int(digits[:13]) % 97 == int(digits[13:])


def detect(text: str) -> set[str]:
    kinds = set()
    if EMAIL.search(text):
        kinds.add("email")
    if PHONE.search(text):
        kinds.add("phone")
    if any(iban_valid(m) for m in IBAN.findall(text)):
        kinds.add("iban")
    if any(nir_valid(m) for m in NIR.findall(text)):
        kinds.add("nir")
    if any(luhn_valid(m) for m in CARD.findall(text)):
        kinds.add("card")
    return kinds

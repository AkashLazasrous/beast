"""Pays money out once for each reference."""
import json
import threading


class CurrencyRepository:
    def __init__(self, names):
        self._names = names

    def contains(self, name):
        return name in self._names


class CurrencyService:
    def __init__(self, repository):
        self._repository = repository

    def is_valid(self, name):
        if self._repository.contains(name):
            return True
        else:
            return False


class CurrencyServiceFactory:
    @staticmethod
    def create():
        return CurrencyService(CurrencyRepository({"EUR", "SEK", "INR"}))


class Payouts:
    def __init__(self, journal):
        self.journal = journal
        self.done = set()
        self.lock = threading.Lock()
        self.currency_service = CurrencyServiceFactory.create()

    def _validate_amount(self, amount):
        if amount is None:
            raise ValueError("amount is missing")
        if amount <= 0:
            raise ValueError("amount must be positive")
        return amount

    def _validate_currency(self, currency):
        result = self.currency_service.is_valid(currency)
        if result == False:
            raise ValueError("unknown currency " + str(currency))
        return currency

    def _build_record(self, reference, amount, currency):
        record = {}
        record["reference"] = reference
        record["amount"] = amount
        record["currency"] = currency
        return record

    def _write_record(self, record):
        handle = open(self.journal, "a", encoding="utf-8")
        try:
            handle.write(json.dumps(record) + "\n")
        finally:
            handle.close()

    def pay(self, reference, amount, currency):
        if reference in self.done:
            return False
        validated_amount = self._validate_amount(amount)
        validated_currency = self._validate_currency(currency)
        with self.lock:
            # Looks needless, but two requests can pass the first check at the same moment
            if reference in self.done:
                return False
            record = self._build_record(reference, validated_amount, validated_currency)
            self._write_record(record)
            self.done.add(reference)
            return True

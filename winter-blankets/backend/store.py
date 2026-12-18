"""Storage: DynamoDB on AWS, a dictionary on your laptop. Both offer the same methods.

An operation for transact() is either
    {"kind": k, "put": row}
or  {"kind": k, "id": i, "require": [(field, ">=" or "=", value)], "add": {...}, "set": {...}}
"""
import os
import threading


class Conflict(Exception):
    """A condition failed, so nothing was written."""


class MemoryStore:
    def __init__(self):
        self.rows = {}
        self.lock = threading.Lock()

    def put(self, kind, row):
        with self.lock:
            self.rows[(kind, row["id"])] = dict(row)

    def get(self, kind, row_id):
        row = self.rows.get((kind, row_id))
        return dict(row) if row else None

    def list(self, kind):
        with self.lock:
            return [dict(r) for (k, _), r in self.rows.items() if k == kind]

    def transact(self, ops):
        with self.lock:
            for op in ops:  # check every condition before changing anything
                for field, test, value in op.get("require", []):
                    row = self.rows.get((op["kind"], op["id"]))
                    ok = row and (row[field] >= value if test == ">=" else row[field] == value)
                    if not ok:
                        raise Conflict()
            for op in ops:
                if "put" in op:
                    self.rows[(op["kind"], op["put"]["id"])] = dict(op["put"])
                    continue
                row = self.rows[(op["kind"], op["id"])]
                for field, delta in op.get("add", {}).items():
                    row[field] += delta
                row.update(op.get("set", {}))


class DynamoStore:
    """One table: pk = kind of record, sk = record id."""

    def __init__(self, table):
        import boto3  # already included in the Lambda runtime
        from boto3.dynamodb.types import TypeDeserializer, TypeSerializer
        self.table = table
        self.client = boto3.client("dynamodb")
        self.pack = TypeSerializer().serialize
        self.unpack = TypeDeserializer().deserialize

    def _key(self, kind, row_id):
        return {"pk": {"S": kind}, "sk": {"S": row_id}}

    def _item(self, kind, row):
        item = {k: self.pack(v) for k, v in row.items()}
        item.update(self._key(kind, row["id"]))
        return item

    def _row(self, item):
        row = {}
        for name, value in item.items():
            if name in ("pk", "sk"):
                continue
            value = self.unpack(value)
            row[name] = value if isinstance(value, str) else int(value)
        return row

    def put(self, kind, row):
        self.client.put_item(TableName=self.table, Item=self._item(kind, row))

    def get(self, kind, row_id):
        if not row_id:
            return None
        found = self.client.get_item(TableName=self.table, Key=self._key(kind, row_id),
                                     ConsistentRead=True)
        return self._row(found["Item"]) if "Item" in found else None

    def list(self, kind):
        pages = self.client.get_paginator("query").paginate(
            TableName=self.table, KeyConditionExpression="pk = :k",
            ExpressionAttributeValues={":k": {"S": kind}}, ConsistentRead=True)
        return [self._row(item) for page in pages for item in page["Items"]]

    def _update(self, op):
        names, values = {}, {}

        def alias(field, value):
            n = len(values)
            names[f"#f{n}"] = field
            values[f":v{n}"] = self.pack(value)
            return f"#f{n}", f":v{n}"

        adds, sets, conditions = [], [], []
        for field, delta in op.get("add", {}).items():
            adds.append(" ".join(alias(field, delta)))
        for field, value in op.get("set", {}).items():
            sets.append(" = ".join(alias(field, value)))
        for field, test, value in op.get("require", []):
            name, placeholder = alias(field, value)
            conditions.append(f"{name} {test} {placeholder}")

        clauses = []
        if adds:
            clauses.append("ADD " + ", ".join(adds))
        if sets:
            clauses.append("SET " + ", ".join(sets))
        update = {"TableName": self.table, "Key": self._key(op["kind"], op["id"]),
                  "UpdateExpression": " ".join(clauses),
                  "ExpressionAttributeNames": names, "ExpressionAttributeValues": values}
        if conditions:
            update["ConditionExpression"] = " AND ".join(conditions)
        return {"Update": update}

    def transact(self, ops):
        writes = [
            {"Put": {"TableName": self.table, "Item": self._item(op["kind"], op["put"])}}
            if "put" in op else self._update(op)
            for op in ops
        ]
        try:
            self.client.transact_write_items(TransactItems=writes)
        except self.client.exceptions.TransactionCanceledException as error:
            raise Conflict() from error


def make_store():
    table = os.environ.get("TABLE_NAME")
    return DynamoStore(table) if table else MemoryStore()

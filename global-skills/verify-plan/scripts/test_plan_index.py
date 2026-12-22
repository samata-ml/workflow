import unittest

import plan_index

HEAD = "| Plan | Status | Authors | Reviewer | Description |\n| --- | --- | --- | --- | --- |\n"


def row(name, status="ready", note="n"):
    return f"| [{name}]({name}.md) | {status} | A (M) | R (M) | {note} |\n"


def table(*rows, before="# Plans\n\n", after="\nTail.\n"):
    return before + HEAD + "".join(rows) + after


class ReconcileTests(unittest.TestCase):
    def test_replaces_the_plan_row_in_place_and_keeps_main_rows(self):
        base = table(row("a"), row("x", "draft"))
        plan = table(row("a"), row("x", "ready"))
        main = table(row("a"), row("x", "draft"), row("b"))
        merged = plan_index.reconcile(main, plan, base, "specification/plans/x.md")
        self.assertEqual(merged, table(row("a"), row("x", "ready"), row("b")))

    def test_appends_the_row_when_main_has_none(self):
        base = table(row("a"))
        plan = table(row("a"), row("x"))
        main = table(row("a"), row("b"))
        merged = plan_index.reconcile(main, plan, base, "x.md")
        self.assertEqual(merged, table(row("a"), row("b"), row("x")))

    def test_appends_when_the_table_has_no_trailing_newline(self):
        base = table(row("a"), after="")
        plan = table(row("a"), row("x"), after="")
        main = table(row("a"), after="").rstrip("\n")
        merged = plan_index.reconcile(main, plan, base, "x.md")
        self.assertEqual(merged, table(row("a"), row("x"), after=""))

    def test_archived_row_keeps_its_file_name_key(self):
        base = table(row("x", "implemented"))
        plan = table(
            "| [x](archive/x.md) | archived | A (M) | R (M) | n |\n",
        )
        main = table(row("x", "implemented"), row("b"))
        merged = plan_index.reconcile(main, plan, base, "specification/plans/archive/x.md")
        self.assertIn("(archive/x.md)", merged)
        self.assertIn(row("b"), merged)

    def test_raises_when_the_plan_changed_another_row(self):
        base = table(row("a"), row("x"))
        for plan in (
            table(row("a", "archived"), row("x")),
            table(row("x")),
            table(row("a"), row("x"), row("c")),
        ):
            with self.assertRaisesRegex(ValueError, "plan index row"):
                plan_index.reconcile(table(row("a"), row("x")), plan, base, "x.md")

    def test_raises_when_the_plan_changed_text_outside_the_table(self):
        base = table(row("a"))
        plan = table(row("a"), row("x"), after="\nOther tail.\n")
        with self.assertRaisesRegex(ValueError, "outside its table"):
            plan_index.reconcile(table(row("a")), plan, base, "x.md")

    def test_raises_for_an_unparsable_table_or_a_missing_plan_row(self):
        good = table(row("a"), row("x"))
        with self.assertRaises(ValueError):
            plan_index.reconcile("no table\n", good, good, "x.md")
        with self.assertRaises(ValueError):
            plan_index.reconcile(good, "no table\n", good, "x.md")
        with self.assertRaises(ValueError):
            plan_index.reconcile(good, good, "no table\n", "x.md")
        with self.assertRaisesRegex(ValueError, "no row for y.md"):
            plan_index.reconcile(good, good, good, "y.md")


if __name__ == "__main__":
    unittest.main()

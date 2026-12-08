"""Profile the four raw CRM extracts before modelling.

Prints every data-quality check that drove a staging / intermediate decision.
Run: python scripts/profile_sources.py  (from the project root)
"""

from pathlib import Path

import pandas as pd

RAW = Path(__file__).resolve().parent.parent / "seeds" / "raw"
CANONICAL_STAGES = {
    "new", "qualified", "proposal", "negotiation", "on hold", "closed won", "closed lost",
}


def load(name: str) -> pd.DataFrame:
    # Read everything as text so we see the raw values, not pandas' guesses.
    return pd.read_csv(RAW / f"{name}.csv", dtype=str, keep_default_na=False)


def section(title: str) -> None:
    print(f"\n=== {title} ===")


def blanks(df: pd.DataFrame) -> dict:
    return {c: int((df[c].str.strip() == "").sum()) for c in df.columns if (df[c].str.strip() == "").any()}


def main() -> None:
    opps = load("src_crm_opportunities")
    tasks = load("src_crm_tasks")
    hist = load("src_opportunity_stage_history")
    people = load("src_sales_people")

    for name, df, pk in [
        ("opportunities", opps, "opportunity_id"),
        ("tasks", tasks, "task_id"),
        ("stage_history", hist, "stage_event_id"),
        ("sales_people", people, "employee_id"),
    ]:
        section(name)
        print(f"rows={len(df)}  distinct {pk}={df[pk].nunique()}  exact duplicate rows={int(df.duplicated().sum())}")
        print(f"blank values per column: {blanks(df)}")
        padded = {c: int((df[c] != df[c].str.strip()).sum()) for c in df.columns if (df[c] != df[c].str.strip()).any()}
        print(f"values with leading/trailing whitespace: {padded}")

    section("opportunities")
    print("test records:", opps.loc[opps.is_test_record.str.lower() == "true", "opportunity_id"].tolist())
    print("null amount:", opps.loc[opps.amount.str.strip() == "", "opportunity_id"].tolist())
    missing_owner = opps.loc[~opps.owner_id.isin(people.employee_id), ["opportunity_id", "owner_id"]]
    print("owner not in sales_people:", missing_owner.to_dict("records"))
    print("is_test_record values:", sorted(opps.is_test_record.unique()))

    section("sales_people")
    print(people[["employee_id", "role", "is_active"]].to_string(index=False))

    section("stage_history")
    print("distinct stage names:", sorted(hist.stage_name.unique()))
    off_map = sorted(set(hist.stage_name.str.strip().str.lower()) - CANONICAL_STAGES)
    print("stage names outside the business mapping:", off_map)
    no_hist = sorted(set(opps.opportunity_id) - set(hist.opportunity_id))
    print("opportunities with no stage history:", no_hist)
    orphan_hist = sorted(set(hist.opportunity_id) - set(opps.opportunity_id))
    print("history rows for unknown opportunities:", orphan_hist)
    ties = hist.groupby(["opportunity_id", "changed_at"]).size()
    print("same-timestamp stage changes:", ties[ties > 1].to_dict())
    first_stage_vs_created = hist.sort_values("changed_at").groupby("opportunity_id").first().join(
        opps.set_index("opportunity_id")["created_at"]
    )
    print("first stage event != opportunity created_at:",
          first_stage_vs_created[first_stage_vs_created.changed_at != first_stage_vs_created.created_at].index.tolist())

    section("tasks")
    print("task_status values:", tasks.task_status.value_counts().to_dict())
    print("tasks with no opportunity_id:", tasks.loc[tasks.opportunity_id.str.strip() == "", "task_id"].tolist())
    print("tasks with null due_date:", tasks.loc[tasks.due_date.str.strip() == "", "task_id"].tolist())
    done = tasks.task_status.str.lower() == "completed"
    print("completed but no completed_at:", tasks.loc[done & (tasks.completed_at == ""), "task_id"].tolist())
    print("completed_at set but status not Completed:", tasks.loc[~done & (tasks.completed_at != ""), "task_id"].tolist())
    print("completed after due date:", tasks.loc[done & (tasks.completed_at.str[:10] > tasks.due_date), "task_id"].tolist())
    print("tasks for unknown opportunities:",
          sorted(set(tasks.opportunity_id) - set(opps.opportunity_id) - {""}))

    section("date formats and range")
    stamps = pd.concat([
        opps.created_at, hist.changed_at, tasks.created_at, tasks.completed_at, tasks.due_date
    ])
    stamps = stamps[stamps != ""]
    print("distinct timestamp patterns:",
          sorted(stamps.str.replace(r"\d", "9", regex=True).unique()))
    activity = pd.concat([hist.changed_at, tasks.created_at, tasks.completed_at])
    activity = activity[activity != ""]
    print("latest recorded activity (stage change / task create / task complete):", activity.max())
    print("latest due date:", tasks.due_date[tasks.due_date != ""].max())


if __name__ == "__main__":
    main()

"""Example Herdr Deck workflow: discover files, then run parallel typed reviews."""
from herdr_deck import Workflow, agent


async def main(wf: Workflow):
    target = wf.args.get("target", "src/")

    wf.phase("Discover")
    files = await wf.run(
        agent(
            role="explorer",
            name="discover-files",
            prompt=f"List up to 5 key source files under {target}. Return a JSON array of file paths.",
            schema={"type": "array", "items": {"type": "string"}},
        )
    )
    wf.log(f"Found {len(files)} files")

    wf.phase("Parallel Review")
    reviews = await wf.parallel(
        files,
        lambda f: agent(
            role="reviewer",
            name=f"review-{f.split('/')[-1]}",
            prompt=f"Review {f} for bugs and edge cases.",
            schema={
                "type": "object",
                "required": ["file", "approved", "issues"],
                "properties": {
                    "file": {"type": "string"},
                    "approved": {"type": "boolean"},
                    "issues": {"type": "array", "items": {"type": "string"}},
                },
            },
        ),
        max_concurrency=3,
    )

    return {
        "reviewed": len(reviews),
        "approved": sum(1 for r in reviews if r["approved"]),
        "reviews": reviews,
    }

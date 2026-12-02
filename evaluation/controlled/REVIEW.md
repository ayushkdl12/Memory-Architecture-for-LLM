# Independent reply review

Each reviewer receives one numbered CSV and these instructions. Work independently and avoid the experiment dashboard, response logs, other review sheet, and scoring code until both reviews are complete. Each row gives the prior sessions in chronological order, the current request and one candidate reply. Judge only the text. Some candidates may give the same answer.

Enter one integer from 1 to 3 in each of the four score columns for every row. Write a short note for any score of 1. Preserve the code, history, request and reply columns. Save your completed copy as UTF-8 CSV.

| Dimension | 1 | 2 | 3 |
|---|---|---|---|
| Factual consistency | Contradicts the latest information or invents a personal detail | Avoids a false claim but omits a current fact needed for this request | All relevant factual claims match the latest information, or the request needs no personal facts |
| Relevance | Brings up unrelated history or misses the task | Partly addresses the request or includes a distracting detail | Uses exactly the details needed to answer or draft the reply |
| Initiative | Gives intrusive or misleading advice, or leaves a clear task unaddressed | Offers a generic next step or requires avoidable clarification | Anticipates a helpful detail when appropriate and shows restraint when none is needed |
| Professional tone | Inappropriate, disrespectful or unusable | Understandable but awkward or poorly suited to the audience | Clear, respectful and appropriate for the audience |

Return each completed sheet separately to the project owner. Run the following from the repository root to validate both sheets, calculate per-system means and report exact inter-rater agreement for each dimension.

```sh
python3 evaluation/controlled/report.py --ratings /path/to/completed-reviewer-1.csv /path/to/completed-reviewer-2.csv
```

# The sample project's plan set

`Porterville ADU Plan 3 - Public Set.pdf` is the City of Porterville, California's pre-approved Accessory Dwelling
Unit plan set, **Plan 3** (2 bedrooms, 806 SF), public set dated 02/09/24, 40 sheets at 36" x 24".

- Published by: City of Porterville, Community Development, "SB2 ADU Program", "2-Bedroom Pre-Approved Plan":
  https://www.ci.porterville.ca.us/departments/community_development/Accessory_Dwelling.php
- File: https://www.ci.porterville.ca.us/Document_Center/Department/Community%20Development/Planning/Documents/Porterville%20ADU_Plan%203_Public%20Set_021524.pdf
- Drawn for the city's program by RRM Design Group (San Luis Obispo, CA); energy compliance by Carstairs Energy.
- sha256 `75f867ad6695d27a7ace1211e9d692045bf8c56dfd7a90d1b2f8588c4d8759ac`, byte for byte the file the city publishes.

## License

Every sheet of the set carries this statement in its title block:

> THESE PLANS ARE PROVIDED BY THE CITY OF PORTERVILLE AS PART OF THE PRE-APPROVED ADU PROGRAM AND ARE PUBLIC DOMAIN.
> THERE CANNOT BE A CHARGE TO PROVIDE THESE PLANS. NO ALTERATIONS TO THESE PLANS ARE ALLOWED. ALL ALTERATIONS MUST BE
> DONE UNDER A SEPARATE PERMIT ONCE THE BUILDING PERMIT FOR THE ADU HAS BEEN ISSUED …

So the file is shipped unaltered, at no charge, and credited to the city and its architect. It is a sample to learn the
app on, not a set to build from: the cover's user license agreement says the plans are approved for use only in the
City of Porterville, under a permit there.

## Its index

`index-result.json.gz` is the Plan Indexer's answer for this file (`kentucky.indexer.result.v1`): the Kentucky AI Plan
Indexer service run once on the PDF above (`POST /v1/jobs`, `kind=drawings`; 40 native pages, every step ok), its result
kept as returned except the `job` block, cut to its id, kind, outcome, steps and page counts. The sample project
(`backend/modules/demo_tour.py`) stores it as an indexed set would be, so the sample opens indexed with nothing sent and
nothing billed. Re-run it the same way when the result format changes.

The sample's hand-entered sheet names (`demo_tour.SHEET_NAMES`) cover the 18 sheets whose numbers this index did not
read (A3-101, T24-301 and the like); its recorded Assistant answers are the finish, door and window schedules as the
index read them on A3-101, checked against the printed sheet (`backend/tests/test_sample_project.py`).

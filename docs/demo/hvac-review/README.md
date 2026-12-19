# HVAC review on the sample plan

[Watch the canvas walkthrough](review.mp4) or use the screenshots below.

The browser ran a local production build on sheet A3-111, page 12 of the [public sample set](../../../backend/data/sample_project/SOURCE.md). The test used a temporary workspace and simulated service responses. The example fan, four-foot unsized run and conflicting schedule tag exercise the controls. They are test inputs, so the screenshots do not measure detection accuracy. The background indexing status reflects the isolated test setup.

The recording starts after the canvas opens and plays at 1.5× speed. The tester opens the review lists, selects a mark, adds two suggestions, keeps them and opens the estimate warning. The tester then cancels.

## Review the discrepancy

![HVAC review areas and conflicting fan marks](review-checks.png)

## Inspect the suggestions

![Two test suggestions in the canvas](review-placed.png)

## Check the estimate before sending

![One kept run requires confirmation because its size is missing](review-estimate.png)

## Inspect the reason for a possible size

Hover over the dashed test duct. The fixture supplies conflicting 10x6 and 14x14 sizes and a proposed 14x14 from the in-line label and measured walls. The run still shows Needs size and keeps its four feet. The sample floor plan and simulated response demonstrate the review control only.

![Review note showing the two readings and the proposed size on the canvas](review-size.png)

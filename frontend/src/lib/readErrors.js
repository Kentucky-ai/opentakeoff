// A document read that cannot run on the company's AI model (backend jobs.NEEDS_IMAGE_MODEL: the model reads text only), in
// the app's terms. Pure, for scripts/test_read_errors.mjs. Live test 2026-12-14: the page showed the provider's raw
// "UnsupportedCapability ... Choose a model that reads images in Settings" with a "Try again" that failed the same way, and
// the sidebar has no Settings: the model picker is the Library's Account & AI section.
export const MODEL_PICKER_PATH = "/library#account-ai";

/** The read stopped (or was refused) because the model reads text only: offer the model picker, never Try again. */
export const jobNeedsModel = (job) => job?.state === "error" && job?.code === "needs_image_model";

/** Where the model is chosen: the server's word when it sent one inside the app, else the Library's Account & AI. */
export const modelPickerPath = (job) => (typeof job?.fix_path === "string" && /^\/library(#[a-z-]+)?$/.test(job.fix_path) ? job.fix_path : MODEL_PICKER_PATH);

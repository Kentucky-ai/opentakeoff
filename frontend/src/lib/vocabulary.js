// The words the product uses for AI review, everywhere (UI rewrite 2026-10-30, audit #59, #60). One verb pair for
// every surface (canvas, chat cards, symbol sweep, tours, backend receipts): an AI result is a *suggestion* until
// the estimator *keeps* it; *dismiss* throws it away. Internal words ("pencil", "candidate", "procedure", "record",
// "receipt", "commit") never reach the user.
import { tx, appLocale } from "../i18n/index.js";
// Getters, so each word is read in the language shown now (a value fixed at import is the language before the
// locale file loaded, which is English).
export const REVIEW = Object.freeze({
  get pending() { return tx("Suggested"); },          // state of an AI result not yet kept
  get kept() { return tx("Kept"); },                  // state after the estimator keeps it
  get keep() { return tx("Keep"); },                  // verb
  get keepAll() { return tx("Keep all"); },
  get dismiss() { return tx("Dismiss"); },            // verb
  get dismissAll() { return tx("Dismiss all"); },
  get review() { return tx("Review"); },
  get question() { return tx("Question"); },          // a choice the documents leave open (Decisions tab)
  get questions() { return tx("Questions"); },
  get by() { return tx("Suggested by OpenTakeoff"); },
});

export const plural = (n, one, many = `${one}s`) => `${n.toLocaleString(appLocale())} ${tx(n === 1 ? one : many)}`;

// "a logo", "an address": the article follows the word (the letterhead note printed "a address").
export const withArticle = (word) => `${/^[aeiou]/i.test(String(word)) ? "an" : "a"} ${word}`;

// The words the product uses for AI review, everywhere (UI rewrite 2026-10-30, audit #59, #60). One verb pair for
// every surface (canvas, chat cards, symbol sweep, tours, backend receipts): an AI result is a *suggestion* until
// the estimator *keeps* it; *dismiss* throws it away. Internal words ("pencil", "candidate", "procedure", "record",
// "receipt", "commit") never reach the user.
import { tx, appLocale } from "../i18n/index.js";
export const REVIEW = Object.freeze({
  pending: "Suggested",          // state of an AI result not yet kept
  kept: "Kept",                  // state after the estimator keeps it
  keep: "Keep",                  // verb
  keepAll: "Keep all",
  dismiss: "Dismiss",            // verb
  dismissAll: "Dismiss all",
  review: "Review",
  question: tx("Question"),          // a choice the documents leave open (Decisions tab)
  questions: "Questions",
  by: "Suggested by OpenTakeoff",
});

export const plural = (n, one, many = `${one}s`) => `${n.toLocaleString(appLocale())} ${tx(n === 1 ? one : many)}`;

// "a logo", "an address": the article follows the word (the letterhead note printed "a address").
export const withArticle = (word) => `${/^[aeiou]/i.test(String(word)) ? "an" : "a"} ${word}`;

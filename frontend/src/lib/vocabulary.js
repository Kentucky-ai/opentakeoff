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

// "3 sheets". Languages with more than two forms (Polish and Russian: 2-4 and 5+ differ, Russian 21 is singular again)
// get the count: i18next picks the language's form by Intl.PluralRules from "<many>_one" / "_few" / "_many" when its file
// has them, else the plural noun as before (W22: "20 pytania", "20 вопросы"). English and two-form languages are unchanged.
export const plural = (n, one, many = `${one}s`) => `${n.toLocaleString(appLocale())} ${n === 1 ? tx(one) : tx(many, { count: n })}`;

// "a logo", "an address": the article follows the word (the letterhead note printed "a address").
export const withArticle = (word) => `${/^[aeiou]/i.test(String(word)) ? "an" : "a"} ${word}`;

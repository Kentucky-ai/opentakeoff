import hooks from "eslint-plugin-react-hooks";
import react from "eslint-plugin-react";
import globals from "globals";
export default [
  { files: ["**/*.{js,jsx,mjs}"], languageOptions: { ecmaVersion: "latest", sourceType: "module", globals: { ...globals.browser, ...globals.node },
      parserOptions: { ecmaFeatures: { jsx: true } } },
    plugins: { "react-hooks": hooks, react },
    settings: { react: { version: "detect" } },
    rules: {
      // bugs, not style
      "no-undef": "error", "no-unreachable": "error", "no-dupe-keys": "error", "no-dupe-else-if": "error",
      "no-self-compare": "error", "no-unsafe-optional-chaining": "error", "no-constant-binary-expression": "error",
      "no-unused-vars": ["warn", { args: "none", ignoreRestSiblings: true, varsIgnorePattern: "^_|^React$" }],
      "react/jsx-key": "error", "react/jsx-no-undef": "error", "react/no-direct-mutation-state": "error",
      "react/jsx-uses-vars": "error", "react/jsx-uses-react": "error",
      "react-hooks/rules-of-hooks": "error", "react-hooks/exhaustive-deps": "warn",
    } },
];

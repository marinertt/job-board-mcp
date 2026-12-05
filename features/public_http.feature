@component
Feature: Free public HTTP job retrieval
  Scenario Outline: Catalog public adapters normalize real page formats
    Given a free <source> source returns public listings
    When the free public source is searched
    Then a source-linked job is returned without paid calls

    Examples:
      | source       |
      | globaljobs   |
      | builtin_jobs |

  Scenario Outline: Unavailable public pages remain explicit failures
    Given a free public source returns <failure>
    When the free public source is searched
    Then the free source is incomplete with an explicit error

    Examples:
      | failure            |
      | HTTP 403           |
      | robots disallow    |
      | changed HTML       |

  Scenario: Paid discovery cannot be invoked
    Given a free globaljobs source returns public listings
    When paid discovery is requested
    Then the request is rejected before any HTTP call

@live
Feature: Live public job board dependencies
  Scenario Outline: A configured public employer board can be read
    Given a live <adapter> employer board is configured
    When the live employer board is searched
    Then the live source responds successfully with valid search results

    Examples:
      | adapter    |
      | greenhouse |
      | lever      |

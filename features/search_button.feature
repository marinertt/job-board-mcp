@browser
Feature: Run Search button
  Background:
    Given the job search workbench is open in a browser
    And a profile and public board have been validated through the UI

  Scenario: Clicking Run Search submits the selected profile and shows jobs
    When I click Run Search
    Then the browser submits the selected profile and only searchable resources
    And the matching job and search counts are displayed
    And editing the catalog disables Run Search until it is validated again

  Scenario: A failed search can be retried
    Given the next search request will fail
    When I click Run Search
    Then a search error is visible and Run Search is enabled again
    When I click Run Search
    Then the matching job and search counts are displayed

  Scenario: Leaving the profile blank searches everything
    Given the profile is cleared
    When I click Run Search
    Then the browser submits an unrestricted profile
    And the matching job and search counts are displayed

  Scenario: Validating a blank profile creates Everything
    Given the profile is cleared
    When I validate the blank profile
    And I click Run Search
    Then the matching job and search counts are displayed

  Scenario: Reference-only catalogs explain why searches cannot run
    Given the default source catalog is restored and validated
    When I try Run Search with source references only
    Then the workbench explains that no searchable sources are configured

  Scenario: Free catalog retrieval returns source-linked jobs
    Given the free public catalog is validated
    When I click Run Search
    Then free catalog jobs are displayed without paid discovery

  Scenario: Excel download preserves literal text and search context
    Given the search returns spreadsheet formula text and a source failure
    When I click Run Search
    And I select only passed results
    And I download the results as xlsx
    Then the workbook contains literal job text and an incomplete-search summary
    And an empty view disables current-view downloads but allows all results

  Scenario: CSV download exports all rows safely for Google Sheets
    Given the search returns spreadsheet formula text and a source failure
    When I click Run Search
    And I select only passed results
    And I choose to export all results
    And I download the results as csv
    Then the CSV includes both results with formula-like text neutralized

  Scenario: Project tabs explain the build and preserve workbench inputs
    When I explore the project tabs
    Then the project explains AI development architecture setup and remaining hardening
    And returning to the workbench preserves my validated profile

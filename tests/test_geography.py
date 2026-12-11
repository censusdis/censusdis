# Copyright (c) 2023 Darren Erik Vengroff
"""Test for geography functionality."""

import unittest
from typing import Mapping, Optional, Tuple
from unittest.mock import MagicMock, Mock, call, patch

from censusdis import CensusApiException
from censusdis.datasets import LODES_OD_MAIN_JT00
from censusdis.geography import CensusGeographyQuerySpec, GeoException, PathSpec
from censusdis.impl.fetch import certificates


class PathSpecFetchTestCase(unittest.TestCase):
    """Test geography metadata downloads without relying on Census availability."""

    @patch("censusdis.impl.fetch.sleep")
    @patch("censusdis.impl.fetch.requests.get")
    def test_retries_transient_unavailability(
        self, requests_get: MagicMock, sleep: MagicMock
    ) -> None:
        """Recover geography metadata after transient Census 503 responses."""
        for year, level_key in [(2009, "geoLevelDisplay"), (2013, "geoLevelId")]:
            with self.subTest(year=year):
                requests_get.reset_mock()
                sleep.reset_mock()
                unavailable = Mock(status_code=503)
                success = Mock(status_code=200)
                success.json.return_value = {
                    "fips": [
                        {
                            level_key: "150",
                            "requires": ["state", "county", "tract"],
                            "name": "block group",
                        }
                    ]
                }
                requests_get.side_effect = [unavailable] * 3 + [success]

                with certificates.use(data_verify="bundle.pem", data_cert="cert.pem"):
                    specs = PathSpec._fetch_path_specs("acs/acs5", year)

                self.assertEqual(
                    ["state", "county", "tract", "block group"], specs["150"].path
                )
                self.assertEqual(4, requests_get.call_count)
                self.assertEqual([call(1), call(2), call(4)], sleep.call_args_list)
                self.assertEqual(
                    f"https://api.census.gov/data/{year}/acs/acs5/geography.json",
                    requests_get.call_args.args[0],
                )
                kwargs = requests_get.call_args.kwargs
                self.assertEqual(120, kwargs["timeout"])
                self.assertEqual("bundle.pem", kwargs["verify"])
                self.assertEqual("cert.pem", kwargs["cert"])

    @patch("censusdis.impl.fetch.sleep")
    @patch("censusdis.impl.fetch.requests.get")
    def test_reports_persistent_unavailability(
        self, requests_get: MagicMock, sleep: MagicMock
    ) -> None:
        """Keep persistent service failures visible as geography errors."""
        requests_get.return_value = Mock(
            status_code=503,
            url="https://api.census.gov/data/2013/acs/acs5/geography.json",
            text="Sorry, the system is currently undergoing maintenance or is busy.",
        )

        with self.assertRaisesRegex(GeoException, "status 503.*maintenance") as exc:
            PathSpec._fetch_path_specs("acs/acs5", 2013)

        self.assertIsInstance(exc.exception.__cause__, CensusApiException)
        self.assertEqual(4, requests_get.call_count)
        self.assertEqual([call(1), call(2), call(4)], sleep.call_args_list)

    @patch("censusdis.impl.fetch.sleep")
    @patch("censusdis.impl.fetch.requests.get")
    def test_does_not_retry_missing_metadata(
        self, requests_get: MagicMock, sleep: MagicMock
    ) -> None:
        """Report permanent HTTP errors immediately."""
        requests_get.return_value = Mock(
            status_code=404,
            url="https://api.census.gov/data/2013/acs/acs5/geography.json",
            text="Not Found",
        )

        with self.assertRaisesRegex(GeoException, "status 404"):
            PathSpec._fetch_path_specs("acs/acs5", 2013)

        requests_get.assert_called_once()
        sleep.assert_not_called()


class CanonicalGeometryTestCase(unittest.TestCase):
    """Test canonical geometry matching."""

    def setUp(self) -> None:
        """Set up before each test."""
        self.dataset = "acs/acs5"
        self.year = 2019

    def test_init_raises(self) -> None:
        """Test that the constructor raises an exception when it should."""
        with self.assertRaises(ValueError):
            PathSpec(["state"])

    def test_partial_match_self(self) -> None:
        """Test the partial match case."""
        # 150 is state:county:tract:block group,
        # which is not a prefix of anything else.
        path_spec = PathSpec.by_number(self.dataset, self.year, "150")
        assert path_spec is not None
        kwargs = {k: "*" for k in path_spec.keys()}

        self.assertTrue(path_spec._partial_match(is_prefix=True, **kwargs))

        partial_matches = PathSpec.partial_matches(
            self.dataset, self.year, is_prefix=True, **kwargs
        )

        self.assertEqual(1, len(partial_matches))
        self.assertEqual(path_spec, partial_matches[0].path_spec)

    def test_partial_match_no_match(self) -> None:
        """Test when there is no match."""
        path_spec = PathSpec.by_number(self.dataset, self.year, "150")
        assert path_spec is not None

        self.assertFalse(path_spec._partial_match(unknown="*"))
        self.assertFalse(path_spec._partial_match(state="034", unknown="*"))

    def test_partial_match_underscore(self) -> None:
        """Test the private match method."""
        # 150 is state:county:tract:block group,
        # which is not a prefix of anything else.
        path_spec = PathSpec.by_number(self.dataset, self.year, "150")
        assert path_spec is not None

        self.assertTrue(path_spec._partial_match(state="34", block_group="12345"))
        self.assertTrue(path_spec._partial_match(is_prefix=False, block_group="12345"))

    def test_partial_matches(self) -> None:
        """Test partial matches."""
        partial_matches = PathSpec.partial_matches(
            self.dataset, self.year, state="034", county="*"
        )
        for bound_path in partial_matches:
            self.assertIn("state", bound_path.path_spec.path)
            self.assertIn("county", bound_path.path_spec.path)

    def test_partial_prefix_match(self) -> None:
        """Test a partial prefix match."""
        bound_path = PathSpec.partial_prefix_match(
            self.dataset, self.year, state="034", county="*"
        )
        assert bound_path is not None

        self.assertEqual("050", bound_path.num)
        self.assertIs(
            PathSpec.by_number(self.dataset, self.year, "050"), bound_path.path_spec
        )

    def test_partial_prefix_match_140(self) -> None:
        """Test a partial prefix match of 140."""
        bound_path = PathSpec.partial_prefix_match(
            self.dataset, self.year, state="034", tract="*"
        )
        assert bound_path is not None

        self.assertEqual("140", bound_path.num)
        self.assertIs(
            PathSpec.by_number(self.dataset, self.year, "140"), bound_path.path_spec
        )

    def test_partial_prefix_match_150(self) -> None:
        """Test a partial prefix match of 150."""
        bound_path = PathSpec.partial_prefix_match(
            self.dataset, self.year, state="034", block_group="*"
        )
        assert bound_path is not None

        self.assertEqual("150", bound_path.num)
        self.assertIs(
            PathSpec.by_number(self.dataset, self.year, "150"), bound_path.path_spec
        )

    def test_full_match(self) -> None:
        """Test full matches."""
        num, path_spec = PathSpec.full_match(self.dataset, self.year, state="*")
        self.assertEqual("040", num)
        self.assertIs(PathSpec.by_number(self.dataset, self.year, "040"), path_spec)

        num, path_spec = PathSpec.full_match(
            self.dataset, self.year, state="34", county="013", tract="019013"
        )
        self.assertEqual("140", num)
        self.assertIs(PathSpec.by_number(self.dataset, self.year, "140"), path_spec)

    def test_full_match_none(self) -> None:
        """Test gull match returns None, None when expected."""
        num, path_spec = PathSpec.full_match(
            self.dataset, self.year, unknown="*", other="foo"
        )
        self.assertIsNone(num)
        self.assertIsNone(path_spec)

    def test_by_number_none(self) -> None:
        """Test with a bad number."""
        self.assertIsNone(PathSpec.by_number(self.dataset, self.year, "999"))

    def test_full_match_all(self) -> None:
        """Test a full match on all components."""
        for num, path_spec in PathSpec.get_path_specs(self.dataset, self.year).items():
            num_match, path_spec_match = PathSpec.full_match(
                self.dataset, self.year, **{k: "*" for k in path_spec.keys()}
            )
            self.assertEqual(num, num_match)
            self.assertIs(path_spec, path_spec_match)

    def test_fill_in(self) -> None:
        """Test filling in missing components."""
        # 150 is state:county:tract:block group.
        path_spec = PathSpec.by_number(self.dataset, self.year, "150")
        assert path_spec is not None

        with self.assertRaises(ValueError):
            path_spec.fill_in()

        with self.assertRaises(ValueError):
            path_spec.fill_in(state="34", county="013", county_subdivision="132")

        filled_in = path_spec.fill_in(state="34", county="013", block_group="*")

        self.assertEqual(
            {"state": "34", "county": "013", "tract": "*", "block group": "*"},
            filled_in,
        )

        filled_in = path_spec.fill_in(**filled_in)

        self.assertEqual(
            {"state": "34", "county": "013", "tract": "*", "block group": "*"},
            filled_in,
        )

        filled_in = path_spec.fill_in(
            state="34", county="013", tract="012345", block_group="3"
        )

        self.assertEqual(
            {"state": "34", "county": "013", "tract": "012345", "block group": "3"},
            filled_in,
        )

    def test_fill_partial_prefix_match(self) -> None:
        """Test filling in a partial prefix match."""
        bound_path = PathSpec.partial_prefix_match(
            self.dataset, self.year, state="34", block_group="*"
        )
        assert bound_path is not None

        self.assertEqual("150", bound_path.num)

        filled_in = bound_path.path_spec.fill_in(state="34", block_group="*")

        self.assertEqual(
            {"state": "34", "county": "*", "tract": "*", "block group": "*"}, filled_in
        )


class CensusGeographyQuerySpecTestCase(unittest.TestCase):
    """Test geographic queries."""

    def setUp(self) -> None:
        """Set up before each test."""
        self.dataset = "acs/acs5"
        self.year = 2013

    def assertEqualExceptKey(
        self,
        t0: Tuple[str, Mapping[str, str]],
        t1: Tuple[str, Mapping[str, str]],
        message: Optional[str] = None,
    ) -> None:
        """
        Assert the url and params are equal except for an API key.

        We might have gotten the key from the environment, and it
        could be different in different environments.
        """
        url0, url1 = t0[0], t1[0]
        params0 = {k: v for k, v in t0[1].items() if k != "key"}
        params1 = {k: v for k, v in t1[1].items() if k != "key"}

        self.assertEqual(url0, url1, message)
        self.assertEqual(params0, params1, message)

    def test_for(self) -> None:
        """Test the for clause in the get params."""
        bound_path = PathSpec.partial_prefix_match(self.dataset, self.year, state="*")
        assert bound_path is not None

        self.assertEqual("040", bound_path.num)
        self.assertEqual(dict(state="*"), bound_path.bindings)

        query_spec = CensusGeographyQuerySpec(
            self.dataset, self.year, ["NAME"], bound_path
        )

        self.assertEqual("state", query_spec.for_component)
        self.assertFalse(query_spec.in_components)

        self.assertEqualExceptKey(
            (
                f"https://api.census.gov/data/{self.year}/{self.dataset}",
                {"for": "state", "get": "NAME"},
            ),
            query_spec.table_url(),
        )

    def test_for_bound(self) -> None:
        """Test the for clause with bound params."""
        bound_path = PathSpec.partial_prefix_match(self.dataset, self.year, state="36")
        assert bound_path is not None

        self.assertEqual("040", bound_path.num)
        self.assertEqual(dict(state="36"), bound_path.bindings)

        query_spec = CensusGeographyQuerySpec(
            self.dataset, self.year, ["NAME"], bound_path
        )

        self.assertEqual("state:36", query_spec.for_component)
        self.assertFalse(query_spec.in_components)

        self.assertEqualExceptKey(
            (
                f"https://api.census.gov/data/{self.year}/{self.dataset}",
                {"for": "state:36", "get": "NAME"},
            ),
            query_spec.table_url(),
        )

    def test_for_in(self) -> None:
        """Test the for and in clauses in the same query."""
        bound_path = PathSpec.partial_prefix_match(
            self.dataset, self.year, state="36", county="001", tract="*"
        )
        assert bound_path is not None

        self.assertEqual("140", bound_path.num)
        self.assertEqual(dict(state="36", county="001", tract="*"), bound_path.bindings)

        query_spec = CensusGeographyQuerySpec(
            self.dataset, self.year, ["NAME"], bound_path
        )

        self.assertEqual("tract", query_spec.for_component)
        self.assertEqual("state:36 county:001", query_spec.in_components)

        self.assertEqualExceptKey(
            (
                f"https://api.census.gov/data/{self.year}/{self.dataset}",
                {"for": "tract", "get": "NAME", "in": "state:36 county:001"},
            ),
            query_spec.table_url(),
        )

    def test_for_in_skip_components(self) -> None:
        """Test the for and in clause on a partial prefix match."""
        bound_path = PathSpec.partial_prefix_match(
            self.dataset, self.year, state="36", block_group="*"
        )
        assert bound_path is not None

        self.assertEqual("150", bound_path.num)
        self.assertEqual(
            {"state": "36", "county": "*", "tract": "*", "block group": "*"},
            # Strip out the environment dependent API key that might be there.
            {k: v for k, v in bound_path.bindings.items() if k != "key"},
        )

        query_spec = CensusGeographyQuerySpec(
            self.dataset, self.year, ["NAME"], bound_path
        )

        self.assertEqual("block group", query_spec.for_component)
        self.assertEqual("state:36 county:* tract:*", query_spec.in_components)

        self.assertEqualExceptKey(
            (
                f"https://api.census.gov/data/{self.year}/{self.dataset}",
                {
                    "for": "block group",
                    "get": "NAME",
                    "in": "state:36 county:* tract:*",
                },
            ),
            query_spec.table_url(),
        )

    def test_for_in_bound(self) -> None:
        """Tets the for and in clauses with bound values."""
        bound_path = PathSpec.partial_prefix_match(
            self.dataset, self.year, state="36", county="001", tract="001802"
        )
        assert bound_path is not None

        self.assertEqual("140", bound_path.num)
        self.assertEqual(
            dict(state="36", county="001", tract="001802"), bound_path.bindings
        )

        query_spec = CensusGeographyQuerySpec(
            self.dataset, self.year, ["NAME"], bound_path
        )

        self.assertEqual("tract:001802", query_spec.for_component)
        self.assertEqual("state:36 county:001", query_spec.in_components)

        self.assertEqualExceptKey(
            (
                f"https://api.census.gov/data/{self.year}/{self.dataset}",
                {"for": "tract:001802", "get": "NAME", "in": "state:36 county:001"},
            ),
            query_spec.table_url(),
        )


class LodesGeographyTestCase(unittest.TestCase):
    """Test geometry for LODES data sets."""

    def setUp(self) -> None:
        """Set up before each test."""
        self.dataset = LODES_OD_MAIN_JT00
        self.vintage = 2020

    def test_lodes_geography(self) -> None:
        """Test geometry for LODES data."""
        path_specs = PathSpec.get_path_specs(self.dataset, self.vintage)

        self.assertEqual(5, len(path_specs))

    def test_bound_path(self) -> None:
        """Test path binding for LODES."""
        # State
        bound_path = PathSpec.partial_prefix_match(
            self.dataset, self.vintage, state="34"
        )
        assert bound_path is not None
        bindings = bound_path.bindings

        self.assertEqual({"state": "34"}, bindings)

        # Wildcart counties.
        bound_path = PathSpec.partial_prefix_match(
            self.dataset, self.vintage, state="34", county="*"
        )
        assert bound_path is not None
        bindings = bound_path.bindings

        self.assertEqual({"state": "34", "county": "*"}, bindings)

        # Wildcard blocks in county. Infer tract wildcard.
        bound_path = PathSpec.partial_prefix_match(
            self.dataset, self.vintage, state="34", county="013", block="*"
        )
        assert bound_path is not None
        bindings = bound_path.bindings

        self.assertEqual(
            {"state": "34", "county": "013", "tract": "*", "block": "*"}, bindings
        )


if __name__ == "__main__":
    unittest.main()

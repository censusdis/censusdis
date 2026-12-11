# Copyright (c) 2023 Darren Erik Vengroff
"""Test plot specifications for the CLI."""

import sys
import unittest
from pathlib import Path
from shutil import rmtree
from typing import Any

import geopandas as gpd
import matplotlib.pyplot as plt
import skimage.io
from matplotlib.figure import Figure
from skimage.metrics import structural_similarity as ssim

from censusdis.cli.yamlspec import DataSpec, PlotSpec


class PlotSpecTestCase(unittest.TestCase):
    """Test plotting from a plot specification."""

    @classmethod
    def setUpClass(cls) -> None:
        """Set up once before all tests."""
        cls.plot_spec_directory = Path(__file__).parent / "data" / "plotspecs"
        cls.data_spec_directory = Path(__file__).parent / "data" / "dataspecs"

        output_dir = Path(__file__).parent / "_test_artifacts" / sys.platform
        rmtree(output_dir, ignore_errors=True)
        output_dir.mkdir(exist_ok=True, parents=True)
        cls.output_dir = output_dir

        cls.expected_dir = Path(__file__).parent / "expected" / sys.platform

    def test_load_plotspec1(self) -> None:
        """Test loading a plotspec."""
        spec = PlotSpec.load_yaml(self.plot_spec_directory / "plotspec1.yaml")

        self.assertIsInstance(spec, PlotSpec)

        self.assertEqual("B25003I_002E", spec.variable)

        self.assertEqual(PlotSpec(variable="B25003I_002E"), spec)

    def test_load_plotspec2(self) -> None:
        """Test loading a plotspec."""
        spec = PlotSpec.load_yaml(self.plot_spec_directory / "plotspec2.yaml")

        self.assertIsInstance(spec, PlotSpec)

        self.assertEqual(
            PlotSpec(
                variable="B25003I_002E",
                title="Test Plot - Population",
                boundary=False,
                with_background=False,
                projection="US",
                legend_format="int",
                plot_kwargs={"figsize": [12, 6], "cmap": "Blues"},
            ),
            spec,
        )

    def assert_structurally_similar(
        self, file0: Path, file1: Path, threshold: float = 0.98, msg: Any = None
    ) -> None:
        """
        Assert that the images stored in two files are structurally similar.

        Parameters
        ----------
        file0
            An image file
        file1
            Another image file
        threshold
            Minimum structural similarity threshold.
        msg
            A message to log on test failure.

        Returns
        -------
            None
        """
        image0 = skimage.io.imread(file0)
        image1 = skimage.io.imread(file1)

        for ii in range(len(image0[0, 0, :])):
            similarity = ssim(image0[:, :, ii], image1[:, :, ii])

            self.assertGreater(similarity, threshold, msg=msg)

    def test_plot(self) -> None:
        """Test plotting."""
        plot_spec = PlotSpec.load_yaml(self.plot_spec_directory / "plotspec2.yaml")
        self.assertIsInstance(plot_spec, PlotSpec)
        data_spec: DataSpec = DataSpec.load_yaml(
            self.data_spec_directory / "dataspec2.yaml"
        )

        png_file_name = "plot_spec.png"
        expected_file = self.expected_dir / png_file_name
        output_file = self.output_dir / png_file_name

        gdf = data_spec.download()
        assert isinstance(gdf, gpd.GeoDataFrame)

        ax = plot_spec.plot(gdf)
        fig = ax.get_figure()
        assert isinstance(fig, Figure)

        fig.savefig(output_file)
        plt.close(fig)

        self.assert_structurally_similar(expected_file, output_file)


if __name__ == "__main__":
    unittest.main()

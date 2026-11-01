import unittest
from verify_ndvi import grid_for_bounds, validate_query

class GridTests(unittest.TestCase):
    def test_outward_alignment_preserves_source_origin(self):
        self.assertEqual(grid_for_bounds([10,0,5,0,-10,105],[6,74,26,104]),([10,0,5,0,-10,105],3,4))
    def test_exact_bounds_no_extra_pixels(self):
        self.assertEqual(grid_for_bounds([10,0,5,0,-10,105],[5,75,25,105]),([10,0,5,0,-10,105],2,3))
    def test_budget_and_rotated_grid_rejected(self):
        for transform,bounds in [([10,0,0,0,-10,0],[0,-10000,10000,0]),([10,1,0,0,-10,0],[0,-10,10,0])]:
            with self.assertRaises(ValueError): grid_for_bounds(transform,bounds)
    def test_query_rejects_ambiguous_or_unbounded_requests(self):
        for bbox,start,end in [([170,0,-170,1],'2024-01-01','2024-02-01'),([0,0,float('nan'),1],'2024-01-01','2024-02-01'),([0,0,1,1],'2024-01-01','2024-01-01'),([0,0,1,1],'2024-01-01','2026-01-01')]:
            with self.assertRaises(ValueError):validate_query(bbox,start,end)
    def test_leap_year_interval(self):
        validate_query([24,60,25,61],'2024-01-01','2025-01-01')

if __name__=='__main__':unittest.main()

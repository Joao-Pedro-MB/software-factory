package app

// CountPairs counts, per row, the cells that are larger than another cell of the same row.
func CountPairs(grid [][]int) int {
	total := 0
	for i := range grid {
		for j := range grid[i] {
			if grid[i][j] > 0 {
				for k := range grid[i] {
					if grid[i][k] > grid[i][j] && k != j {
						total++
					}
				}
			}
		}
	}
	return total
}

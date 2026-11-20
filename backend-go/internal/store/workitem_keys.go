package store

import (
	"context"
	"errors"
	"github.com/jackc/pgx/v5"
	"strconv"
	"strings"
)

func (s *Store) WorkItemByKey(ctx context.Context, key string) (WorkItem, error) {
	if split := strings.LastIndex(key, "-"); split > 0 {
		tail := key[split+1:]
		digits := tail != ""
		for _, c := range tail {
			if c < '0' || c > '9' {
				digits = false
			}
		}
		if number, err := strconv.ParseInt(tail, 10, 32); digits && err == nil && number >= 1 {
			item, err := scanWorkItemRow(s.pool.QueryRow(ctx, workItemSelect+` WHERE p.key=$1 AND w.number=$2`, key[:split], number))
			if err == nil {
				return item, nil
			}
			if !errors.Is(err, pgx.ErrNoRows) && !errors.Is(err, ErrNotFound) {
				return WorkItem{}, err
			}
		}
	}
	var id string
	err := s.pool.QueryRow(ctx, `SELECT work_item_id::text FROM work_item_key_aliases WHERE key=$1`, key).Scan(&id)
	if errors.Is(err, pgx.ErrNoRows) {
		return WorkItem{}, ErrNotFound
	}
	if err != nil {
		return WorkItem{}, err
	}
	return s.WorkItemByID(ctx, id)
}

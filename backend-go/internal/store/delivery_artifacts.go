package store

import (
	"bytes"
	"context"
	"crypto/sha256"
	"encoding/json"
	"errors"
	"fmt"
	"io"
	"os"
	"path/filepath"
	"slices"
	"strings"

	"github.com/jackc/pgx/v5"
	"github.com/woyin/RDTools/backend-go/internal/authz"
)

// DeliveryArtifactInput carries artifact content and the claimed project, repository, and execution lineage.
type DeliveryArtifactInput struct {
	Project, Kind, Trust                                                            string
	Content                                                                         []byte
	Attempt                                                                         int
	Run, AttemptID, WorkItem, Repository, InputVersion, Operation, Base, Head, Tree *string
	Manifest                                                                        map[string]any
}

// DeliveryArtifactReceipt describes the stored artifact, its content digest, and its lineage metadata.
type DeliveryArtifactReceipt struct {
	ID, Project, Path, Digest string
	Size                      int
	Hash                      *string
	Metadata                  json.RawMessage
}

const deliveryArtifactColumns = `id,project_id,storage_path,sha256,size_bytes,request_hash,to_jsonb(a)`

func scanDeliveryArtifact(row pgx.Row) (DeliveryArtifactReceipt, error) {
	var receipt DeliveryArtifactReceipt
	err := row.Scan(&receipt.ID, &receipt.Project, &receipt.Path, &receipt.Digest, &receipt.Size, &receipt.Hash, &receipt.Metadata)
	return receipt, err
}

// StoreDeliveryArtifact checks project create permission and resolves lineage before persisting content and the idempotency binding.
func (s *Store) StoreDeliveryArtifact(ctx context.Context, p authz.Principal, root string, in DeliveryArtifactInput) (DeliveryArtifactReceipt, error) {
	var empty DeliveryArtifactReceipt
	fail := func(detail string) (DeliveryArtifactReceipt, error) {
		return empty, ProjectCRUDDetailError{Status: 422, Detail: detail}
	}
	if err := authz.EnsureProjectPermission(ctx, s.pool, p, &in.Project, authz.ResourceCodeAgent, authz.ActionCreate); err != nil {
		return empty, err
	}
	if in.Attempt < 1 {
		return fail("attempt 必须大于等于 1")
	}
	if in.Trust == "" {
		in.Trust = "self_reported"
	}
	if !slices.Contains([]string{"self_reported", "trusted_runner", "trusted_provider"}, in.Trust) {
		return fail("产物来源信任类型无效")
	}
	if in.Operation != nil {
		id := strings.TrimSpace(*in.Operation)
		if id == "" || len([]rune(id)) > 100 {
			return fail("operation_id 长度无效")
		}
		in.Operation = &id
	}
	if in.Manifest != nil {
		if _, err := json.Marshal(in.Manifest); err != nil {
			return fail("产物元数据不是有效 JSON")
		}
	}
	tx, err := s.pool.Begin(ctx)
	if err != nil {
		return empty, err
	}
	defer tx.Rollback(ctx)
	if err := resolveDeliveryArtifactLineage(ctx, tx, &in); err != nil {
		return empty, err
	}
	digest := fmt.Sprintf("%x", sha256.Sum256(in.Content))
	_, hash, err := approvalManifestHash(map[string]any{"project_id": in.Project, "work_item_id": in.WorkItem, "repository_id": in.Repository, "run_id": in.Run, "attempt_id": in.AttemptID, "attempt": in.Attempt, "input_version": in.InputVersion, "kind": in.Kind, "trust_source": in.Trust, "base_revision": in.Base, "head_revision": in.Head, "target_tree": in.Tree, "sha256": digest, "size_bytes": len(in.Content), "manifest": in.Manifest})
	if err != nil {
		return fail("产物元数据不是有效 JSON")
	}
	lookup := func() (DeliveryArtifactReceipt, error) {
		receipt, err := scanDeliveryArtifact(tx.QueryRow(ctx, `SELECT `+deliveryArtifactColumns+` FROM delivery_artifacts a WHERE created_by=$1 AND operation_id=$2`, p.UserID, in.Operation))
		if err != nil {
			return empty, err
		}
		if receipt.Hash == nil || *receipt.Hash != hash {
			return empty, deliveryConflict("operation_id 已用于不同的交付产物")
		}
		if err := verifyDeliveryContent(receipt.Path, receipt.Digest, receipt.Size, io.Discard); err != nil {
			return empty, err
		}
		return receipt, nil
	}
	if in.Operation != nil {
		if result, err := lookup(); !errors.Is(err, pgx.ErrNoRows) {
			return result, err
		}
	}
	root, err = filepath.Abs(root)
	if err != nil {
		return empty, err
	}
	path := filepath.Join(root, digest[:2], digest[2:4], digest)
	if err := publishDeliveryContent(path, digest, in.Content); err != nil {
		return empty, err
	}
	receipt, err := scanDeliveryArtifact(tx.QueryRow(ctx, `INSERT INTO delivery_artifacts AS a
 (id,project_id,run_id,attempt_id,attempt,work_item_id,repository_id,input_version,created_by,trust_source,operation_id,request_hash,kind,base_revision,head_revision,target_tree,sha256,size_bytes,storage_path,manifest)
 VALUES(gen_random_uuid(),$1,$2,$3,$4,$5,$6,$7,$8,$9,$10,$11,$12,$13,$14,$15,$16,$17,$18,$19::json)
 ON CONFLICT(created_by,operation_id) DO NOTHING RETURNING `+deliveryArtifactColumns, in.Project, in.Run, in.AttemptID, in.Attempt, in.WorkItem, in.Repository, in.InputVersion, p.UserID, in.Trust, in.Operation, hash, in.Kind, in.Base, in.Head, in.Tree, digest, len(in.Content), path, in.Manifest))
	if errors.Is(err, pgx.ErrNoRows) {
		receipt, err = lookup()
	}
	if err != nil {
		return empty, err
	}
	return receipt, tx.Commit(ctx)
}

// resolveDeliveryArtifactLineage resolves item, repository, and run associations from persisted rows and rejects conflicting attempt or input-version claims.
func resolveDeliveryArtifactLineage(ctx context.Context, q Querier, in *DeliveryArtifactInput) error {
	itemRepo := func(id string, detail string) error {
		return deliveryArtifactResolveItemRepository(ctx, q, in, id, detail)
	}
	if in.WorkItem != nil {
		if err := itemRepo(*in.WorkItem, "交付产物事项与项目不匹配"); err != nil {
			return err
		}
	}
	if in.Run != nil {
		var item, repo, version *string
		err := q.QueryRow(ctx, `SELECT work_item_id,repository_id,input_version FROM coding_agent_runs WHERE id=$1 AND project_id=$2`, in.Run, in.Project).Scan(&item, &repo, &version)
		if errors.Is(err, pgx.ErrNoRows) {
			return deliveryConflict("交付产物运行与项目不匹配")
		}
		if err != nil {
			return err
		}
		if in.WorkItem != nil && item == nil {
			return deliveryConflict("交付产物事项未绑定到该运行")
		}
		if !deliveryArtifactBinding(in.WorkItem, item) {
			return deliveryConflict("交付产物运行与事项不匹配")
		}
		if item != nil {
			if err := itemRepo(*item, "交付产物运行事项与项目不匹配"); err != nil {
				return err
			}
		}
		if in.Repository != nil && repo == nil {
			return deliveryConflict("交付产物仓库未绑定到该运行")
		}
		if !deliveryArtifactBinding(in.Repository, repo) {
			return deliveryConflict("交付产物运行与仓库不匹配")
		}
		if !deliveryArtifactBinding(in.InputVersion, version) {
			return deliveryConflict("交付产物运行输入版本不匹配")
		}
		in.WorkItem, in.Repository, in.InputVersion = item, repo, version
	} else if in.AttemptID != nil {
		return ProjectCRUDDetailError{Status: 422, Detail: "attempt_id 必须关联编码运行"}
	}
	if in.Repository != nil {
		var valid bool
		if err := q.QueryRow(ctx, `SELECT EXISTS(SELECT 1 FROM repositories WHERE id=$1 AND project_id=$2)`, in.Repository, in.Project).Scan(&valid); err != nil {
			return err
		}
		if !valid {
			return deliveryConflict("交付产物仓库与项目不匹配")
		}
	}
	if in.AttemptID != nil {
		var run *string
		err := q.QueryRow(ctx, `SELECT j.coding_run_id FROM execution_attempts a JOIN execution_jobs j ON j.id=a.job_id WHERE a.id=$1 AND a.attempt=$2`, in.AttemptID, in.Attempt).Scan(&run)
		if errors.Is(err, pgx.ErrNoRows) {
			return deliveryConflict("交付产物执行尝试不匹配")
		}
		if err != nil {
			return err
		}
		if !deliveryArtifactBinding(in.Run, run) {
			return deliveryConflict("交付产物尝试不属于该编码运行")
		}
	}
	return nil
}

func deliveryArtifactBinding(input, actual *string) bool {
	return input == nil || (actual != nil && *input == *actual)
}

func verifyDeliveryContent(path, digest string, size int, dest io.Writer) error {
	handle, err := os.Open(path)
	if errors.Is(err, os.ErrNotExist) {
		return deliveryConflict("产物内容已丢失")
	}
	if err != nil {
		return err
	}
	defer handle.Close()
	stat, err := handle.Stat()
	if err != nil {
		return err
	}
	if !stat.Mode().IsRegular() {
		return deliveryConflict("产物内容已丢失")
	}
	if stat.Size() != int64(size) {
		return deliveryConflict("产物内容与保存的摘要不一致")
	}
	hash := sha256.New()
	n, err := io.Copy(io.MultiWriter(dest, hash), io.LimitReader(handle, int64(size)+1))
	if err != nil {
		return err
	}
	if n != int64(size) || fmt.Sprintf("%x", hash.Sum(nil)) != digest {
		return deliveryConflict("产物内容与保存的摘要不一致")
	}
	return nil
}

func publishDeliveryContent(path, digest string, content []byte) error {
	dir := filepath.Dir(path)
	if err := os.MkdirAll(dir, 0700); err != nil {
		return err
	}
	file, err := os.CreateTemp(dir, "."+digest+"-*")
	if err != nil {
		return err
	}
	defer os.Remove(file.Name())
	defer file.Close()
	if _, err := file.Write(content); err != nil {
		return err
	}
	if err := file.Sync(); err != nil {
		return err
	}
	if err := file.Close(); err != nil {
		return err
	}
	err = os.Link(file.Name(), path)
	if errors.Is(err, os.ErrExist) {
		return verifyDeliveryContent(path, digest, len(content), io.Discard)
	}
	if err != nil {
		return err
	}
	directory, err := os.Open(dir)
	if err != nil {
		return err
	}
	defer directory.Close()
	return directory.Sync()
}

// ReadDeliveryArtifact checks project view permission and verifies the stored bytes against the receipt before returning them.
func (s *Store) ReadDeliveryArtifact(ctx context.Context, p authz.Principal, id string) (DeliveryArtifactReceipt, []byte, error) {
	artifact, err := scanDeliveryArtifact(s.pool.QueryRow(ctx, `SELECT `+deliveryArtifactColumns+` FROM delivery_artifacts a WHERE id=$1`, id))
	if errors.Is(err, pgx.ErrNoRows) {
		return artifact, nil, pmMissing("产物不存在")
	}
	if err != nil {
		return artifact, nil, err
	}
	if err := authz.EnsureProjectPermission(ctx, s.pool, p, &artifact.Project, authz.ResourceCodeAgent, authz.ActionView); err != nil {
		return artifact, nil, err
	}
	var content bytes.Buffer
	if err := verifyDeliveryContent(artifact.Path, artifact.Digest, artifact.Size, &content); err != nil {
		return artifact, nil, err
	}
	return artifact, content.Bytes(), nil
}

// DeliveryTreeEntry describes a path and its content identity in a delivery tree.
type DeliveryTreeEntry struct{ Path, SHA256 string }

// DeliveryContentTreeDigest computes a stable fingerprint for the supplied delivery tree entries.
func DeliveryContentTreeDigest(entries []DeliveryTreeEntry) *string {
	if len(entries) == 0 {
		return nil
	}
	lines := make([]string, 0, len(entries))
	for _, entry := range entries {
		if entry.SHA256 != "" {
			lines = append(lines, entry.Path+":"+entry.SHA256)
		}
	}
	slices.Sort(lines)
	digest := fmt.Sprintf("%x", sha256.Sum256([]byte(strings.Join(lines, "\n"))))
	return &digest
}

func deliveryArtifactResolveItemRepository(ctx context.Context, q Querier, in *DeliveryArtifactInput, id, detail string) error {
	var repo *string
	err := q.QueryRow(ctx, `SELECT target_repository_id FROM work_items WHERE id=$1 AND project_id=$2`, id, in.Project).Scan(&repo)
	if errors.Is(err, pgx.ErrNoRows) {
		return deliveryConflict(detail)
	}
	if err != nil {
		return err
	}
	if repo != nil {
		if in.Repository != nil && *in.Repository != *repo {
			return deliveryConflict("交付产物仓库与事项不匹配")
		}
		in.Repository = repo
	}
	return nil
}

package api

import (
	"crypto/rand"
	"encoding/hex"
	"errors"
	"fmt"
	"github.com/woyin/RDTools/backend-go/internal/authz"
	"github.com/woyin/RDTools/backend-go/internal/store"
	"io"
	"mime"
	"net/http"
	"os"
	"path/filepath"
)

const attachmentMaxSize int64 = 25 * 1024 * 1024

var attachmentTypes = map[string]bool{"image/jpeg": true, "image/png": true, "image/gif": true, "image/webp": true, "image/svg+xml": true, "application/pdf": true, "application/msword": true, "application/vnd.openxmlformats-officedocument.wordprocessingml.document": true, "application/vnd.ms-excel": true, "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet": true, "application/vnd.ms-powerpoint": true, "application/vnd.openxmlformats-officedocument.presentationml.presentation": true, "text/plain": true, "text/csv": true, "text/markdown": true, "application/zip": true, "application/x-tar": true, "application/gzip": true, "application/json": true, "application/xml": true, "text/html": true}

// RegisterAttachmentRoutes registers attachment routes with ./uploads and a 25 MiB per-file limit.
func (s *Server) RegisterAttachmentRoutes(mux *http.ServeMux) {
	s.RegisterAttachmentRoutesWithStorage(mux, "./uploads", attachmentMaxSize)
}

// RegisterAttachmentRoutesWithStorage registers /api/v1/attachments routes using dir for uploads and maxBytes to cap each file.
func (s *Server) RegisterAttachmentRoutesWithStorage(mux *http.ServeMux, dir string, maxBytes int64) {
	mux.HandleFunc("POST /api/v1/attachments/upload", func(w http.ResponseWriter, r *http.Request) { s.attachmentRequest(w, r, "upload", dir, maxBytes) })
	mux.HandleFunc("GET /api/v1/attachments/{$}", func(w http.ResponseWriter, r *http.Request) { s.attachmentRequest(w, r, "list", dir, maxBytes) })
	mux.HandleFunc("GET /api/v1/attachments/{attachment_id}/download", func(w http.ResponseWriter, r *http.Request) { s.attachmentRequest(w, r, "download", dir, maxBytes) })
	mux.HandleFunc("DELETE /api/v1/attachments/{attachment_id}", func(w http.ResponseWriter, r *http.Request) { s.attachmentRequest(w, r, "delete", dir, maxBytes) })
}

// attachmentRequest validates the relevant path, query or multipart identifiers after authenticating the caller.
func (s *Server) attachmentRequest(w http.ResponseWriter, r *http.Request, op, dir string, maxBytes int64) {
	user, failure := s.currentUser(r)
	if failure != nil {
		writeDetail(w, failure.status, failure.detail, map[string]string{"WWW-Authenticate": "Bearer"})
		return
	}
	p := principal(user)
	fail := func(err error) { s.writeWorkItemError(w, err) }
	id := r.PathValue("attachment_id")
	if id != "" && !uuidPattern.MatchString(id) {
		writeFieldErrors(w, uuidField(pathLoc("attachment_id"), id))
		return
	}
	if op == "download" || op == "delete" {
		s.attachmentItemRequest(w, r, p, op, id, fail)
		return
	}
	kind, entity := "", ""
	if op == "list" {
		kind = r.URL.Query().Get("entity_type")
		entity = r.URL.Query().Get("entity_id")
		for _, f := range []string{"entity_type", "entity_id"} {
			if !r.URL.Query().Has(f) {
				writeFieldErrors(w, missingField("query", f))
				return
			}
		}
	} else {
		// Multipart files spool to disk; the per-file limit is enforced while copying.
		if err := r.ParseMultipartForm(1024 * 1024); err != nil {
			writeDetail(w, 400, "There was an error parsing the body", nil)
			return
		}
		if r.MultipartForm != nil {
			defer r.MultipartForm.RemoveAll()
		}
		kind = r.FormValue("entity_type")
		entity = r.FormValue("entity_id")
		for _, f := range []string{"entity_type", "entity_id"} {
			if _, ok := r.MultipartForm.Value[f]; !ok {
				writeFieldErrors(w, missingField("body", f))
				return
			}
		}
	}
	loc := queryLoc("entity_id")
	if op == "upload" {
		loc = bodyLoc("entity_id")
	}
	if !uuidPattern.MatchString(entity) {
		writeFieldErrors(w, uuidField(loc, entity))
		return
	}
	if op == "list" {
		out, err := s.store.ListAttachments(r.Context(), p, kind, entity)
		if err != nil {
			fail(err)
			return
		}
		writeJSON(w, 200, out)
		return
	}
	s.attachmentSaveUpload(w, r, p, kind, entity, dir, maxBytes, fail)
}

func (s *Server) attachmentItemRequest(w http.ResponseWriter, r *http.Request, p authz.Principal, op, id string, fail func(error)) {
	b, err := s.store.Attachment(r.Context(), id)
	if err != nil {
		fail(err)
		return
	}
	if op == "delete" {
		err = s.store.DeleteAttachment(r.Context(), p, id, func(path string) error {
			e := os.Remove(path)
			if errors.Is(e, os.ErrNotExist) {
				return nil
			}
			return e
		})
		if err != nil {
			fail(err)
			return
		}
		w.WriteHeader(204)
		return
	}
	if err = s.store.AttachmentAccess(r.Context(), p, b["entity_type"].(string), b["entity_id"].(string), authz.ActionView); err != nil {
		fail(err)
		return
	}
	file, err := os.Open(b["storage_path"].(string))
	if errors.Is(err, os.ErrNotExist) {
		writeDetail(w, 404, "文件不存在", nil)
		return
	}
	if err != nil {
		fail(err)
		return
	}
	defer file.Close()
	stat, err := file.Stat()
	if err != nil {
		fail(err)
		return
	}
	w.Header().Set("Content-Type", b["content_type"].(string))
	w.Header().Set("Content-Disposition", mime.FormatMediaType("attachment", map[string]string{"filename": b["filename"].(string)}))
	http.ServeContent(w, r, b["filename"].(string), stat.ModTime(), file)
}

// attachmentSaveUpload removes a partially written file unless its metadata is persisted.
func (s *Server) attachmentSaveUpload(w http.ResponseWriter, r *http.Request, p authz.Principal, kind, entity, dir string, maxBytes int64, fail func(error)) {
	if err := s.store.AttachmentAccess(r.Context(), p, kind, entity, authz.ActionCreate); err != nil {
		fail(err)
		return
	}
	file, header, err := r.FormFile("file")
	if err != nil {
		writeFieldErrors(w, missingField("body", "file"))
		return
	}
	defer file.Close()
	if header.Filename == "" {
		writeDetail(w, 400, "文件名不能为空", nil)
		return
	}
	contentType := header.Header.Get("Content-Type")
	if contentType == "" {
		contentType = "application/octet-stream"
	}
	if !attachmentTypes[contentType] {
		writeDetail(w, 400, "不允许的文件类型: "+contentType, nil)
		return
	}
	name := filepath.Base(header.Filename)
	random := make([]byte, 16)
	if _, err = rand.Read(random); err != nil {
		fail(err)
		return
	}
	folder := filepath.Join(dir, kind, entity)
	if err = os.MkdirAll(folder, 0755); err != nil {
		fail(err)
		return
	}
	path := filepath.Join(folder, hex.EncodeToString(random)+"_"+name)
	output, err := os.OpenFile(path, os.O_WRONLY|os.O_CREATE|os.O_EXCL, 0600)
	if err != nil {
		fail(err)
		return
	}
	saved := false
	defer func() {
		if !saved {
			os.Remove(path)
		}
	}()
	size, copyErr := io.Copy(output, io.LimitReader(file, maxBytes+1))
	closeErr := output.Close()
	if copyErr != nil {
		fail(copyErr)
		return
	}
	if closeErr != nil {
		fail(closeErr)
		return
	}
	if size > maxBytes {
		writeDetail(w, 400, fmt.Sprintf("文件大小超过限制 (最大 %dMB)", maxBytes/(1024*1024)), nil)
		return
	}
	out, err := s.store.CreateAttachment(r.Context(), p, store.WikiObject{"entity_type": kind, "entity_id": entity, "filename": name, "content_type": contentType, "file_size": size, "storage_path": path})
	if err != nil {
		fail(err)
		return
	}
	saved = true
	writeJSON(w, 201, out)
}

package api

import (
	"context"
	"encoding/json"
	"errors"
	"net/http"
	"time"

	"github.com/jackc/pgx/v5"

	"github.com/woyin/RDTools/backend-go/internal/authz"
	"github.com/woyin/RDTools/backend-go/internal/store"
)

// In-app notification endpoints. The reference is app/notifications/router.py.
var channelTypes = []string{"in_app", "webhook", "email", "slack"}

func nullablePythonDateTime(value *time.Time) *string {
	if value == nil {
		return nil
	}
	formatted := pythonDateTime(*value)
	return &formatted
}

type notificationResponse struct {
	ID                string  `json:"id"`
	ProjectID         string  `json:"project_id"`
	ChannelID         *string `json:"channel_id"`
	RecipientID       *string `json:"recipient_id"`
	Title             string  `json:"title"`
	Message           string  `json:"message"`
	Status            string  `json:"status"`
	ProviderResponse  *string `json:"provider_response"`
	SentAt            *string `json:"sent_at"`
	ReadAt            *string `json:"read_at"`
	RelatedEntityType *string `json:"related_entity_type"`
	RelatedEntityID   *string `json:"related_entity_id"`
	CreatedAt         string  `json:"created_at"`
	UpdatedAt         string  `json:"updated_at"`
}

func toNotificationResponse(item store.Notification) notificationResponse {
	return notificationResponse{
		ID:                item.ID,
		ProjectID:         item.ProjectID,
		ChannelID:         item.ChannelID,
		RecipientID:       item.RecipientID,
		Title:             item.Title,
		Message:           item.Message,
		Status:            item.Status,
		ProviderResponse:  item.ProviderResponse,
		SentAt:            nullablePythonDateTime(item.SentAt),
		ReadAt:            nullablePythonDateTime(item.ReadAt),
		RelatedEntityType: item.RelatedEntityType,
		RelatedEntityID:   item.RelatedEntityID,
		CreatedAt:         pythonDateTime(item.CreatedAt),
		UpdatedAt:         pythonDateTime(item.UpdatedAt),
	}
}

type channelResponse struct {
	ID          string  `json:"id"`
	ProjectID   string  `json:"project_id"`
	Name        string  `json:"name"`
	ChannelType string  `json:"channel_type"`
	Target      *string `json:"target"`
	IsActive    bool    `json:"is_active"`
	CreatedAt   string  `json:"created_at"`
	UpdatedAt   string  `json:"updated_at"`
}

func toChannelResponse(channel store.NotificationChannel) channelResponse {
	return channelResponse{
		ID:          channel.ID,
		ProjectID:   channel.ProjectID,
		Name:        channel.Name,
		ChannelType: channel.ChannelType,
		Target:      channel.Target,
		IsActive:    channel.IsActive,
		CreatedAt:   pythonDateTime(channel.CreatedAt),
		UpdatedAt:   pythonDateTime(channel.UpdatedAt),
	}
}

// projectIDRequired reads the required project_id query parameter.
func notificationProjectID(w http.ResponseWriter, r *http.Request) (*string, bool) {
	return queryProjectID(w, r)
}

// listNotifications ports notifications.router.list_notifications.
func (s *Server) listNotifications(w http.ResponseWriter, r *http.Request) {
	user, ok := s.requireUser(w, r)
	if !ok {
		return
	}
	projectID, ok := notificationProjectID(w, r)
	if !ok {
		return
	}
	limit, problem := readQueryInt(r, "limit", 50, 1, 200)
	if problem != nil {
		writeFieldErrors(w, *problem)
		return
	}
	offset, problem := readQueryInt(r, "offset", 0, 0, 1<<30)
	if problem != nil {
		writeFieldErrors(w, *problem)
		return
	}
	if !s.projectGuard(w, r, user, projectID, authz.ResourceAnalytics, authz.ActionView) {
		return
	}
	items, err := s.store.Notifications(r.Context(), s.poolQuerier(), *projectID, user.ID, limit, offset)
	if err != nil {
		writeDetail(w, http.StatusInternalServerError, "数据库错误", nil)
		return
	}
	rows := make([]notificationResponse, 0, len(items))
	for _, item := range items {
		rows = append(rows, toNotificationResponse(item))
	}
	writeJSON(w, http.StatusOK, rows)
}

// unreadNotificationCount ports notifications.router.unread_count.
func (s *Server) unreadNotificationCount(w http.ResponseWriter, r *http.Request) {
	user, ok := s.requireUser(w, r)
	if !ok {
		return
	}
	projectID, ok := notificationProjectID(w, r)
	if !ok {
		return
	}
	if !s.projectGuard(w, r, user, projectID, authz.ResourceAnalytics, authz.ActionView) {
		return
	}
	count, err := s.store.UnreadCount(r.Context(), s.poolQuerier(), *projectID, user.ID)
	if err != nil {
		writeDetail(w, http.StatusInternalServerError, "数据库错误", nil)
		return
	}
	writeJSON(w, http.StatusOK, map[string]int{"count": count})
}

// markNotificationRead ports notifications.router.mark_notification_read.
func (s *Server) markNotificationRead(w http.ResponseWriter, r *http.Request) {
	user, ok := s.requireUser(w, r)
	if !ok {
		return
	}
	notificationID := r.PathValue("notificationID")
	if !uuidPattern.MatchString(notificationID) {
		writeFieldErrors(w, uuidField(pathLoc("notification_id"), notificationID))
		return
	}
	err := s.store.MarkNotificationRead(r.Context(), s.poolQuerier(), notificationID, user.ID)
	switch {
	case errors.Is(err, store.ErrNotificationNotFound):
		writeDetail(w, http.StatusNotFound, "通知不存在", nil)
		return
	case err != nil:
		writeDetail(w, http.StatusInternalServerError, "数据库错误", nil)
		return
	}
	// The reference answers 204 with a JSON content type.
	w.Header().Set("Content-Type", "application/json")
	w.WriteHeader(http.StatusNoContent)
}

// markAllNotificationsRead ports notifications.router.mark_all_read.
func (s *Server) markAllNotificationsRead(w http.ResponseWriter, r *http.Request) {
	user, ok := s.requireUser(w, r)
	if !ok {
		return
	}
	projectID, ok := notificationProjectID(w, r)
	if !ok {
		return
	}
	if !s.projectGuard(w, r, user, projectID, authz.ResourceAnalytics, authz.ActionView) {
		return
	}
	marked, err := s.store.MarkAllNotificationsRead(r.Context(), s.poolQuerier(), *projectID, user.ID)
	if err != nil {
		writeDetail(w, http.StatusInternalServerError, "数据库错误", nil)
		return
	}
	writeJSON(w, http.StatusOK, map[string]int64{"marked": marked})
}

// listNotificationChannels ports notifications.router.list_channels.
func (s *Server) listNotificationChannels(w http.ResponseWriter, r *http.Request) {
	user, ok := s.requireUser(w, r)
	if !ok {
		return
	}
	projectID, ok := notificationProjectID(w, r)
	if !ok {
		return
	}
	limit, problem := readQueryInt(r, "limit", 50, 1, 200)
	if problem != nil {
		writeFieldErrors(w, *problem)
		return
	}
	offset, problem := readQueryInt(r, "offset", 0, 0, 1<<30)
	if problem != nil {
		writeFieldErrors(w, *problem)
		return
	}
	if !s.projectGuard(w, r, user, projectID, authz.ResourceSettings, authz.ActionView) {
		return
	}
	channels, err := s.store.NotificationChannels(r.Context(), s.poolQuerier(), *projectID, limit, offset)
	if err != nil {
		writeDetail(w, http.StatusInternalServerError, "数据库错误", nil)
		return
	}
	rows := make([]channelResponse, 0, len(channels))
	for _, channel := range channels {
		rows = append(rows, toChannelResponse(channel))
	}
	writeJSON(w, http.StatusOK, rows)
}

// createNotificationChannel ports notifications.router.create_channel.
func (s *Server) createNotificationChannel(w http.ResponseWriter, r *http.Request) {
	user, ok := s.requireUser(w, r)
	if !ok {
		return
	}
	var body struct {
		ProjectID   *string `json:"project_id"`
		Name        *string `json:"name"`
		ChannelType *string `json:"channel_type"`
		Target      *string `json:"target"`
		IsActive    *bool   `json:"is_active"`
	}
	if err := json.Unmarshal(readBody(r), &body); err != nil {
		writeFieldErrors(w, malformedJSON(err))
		return
	}
	problems := []fieldError{}
	if body.ProjectID == nil {
		problems = append(problems, missingField("body", "project_id"))
	} else if !uuidPattern.MatchString(*body.ProjectID) {
		problems = append(problems, uuidField(bodyLoc("project_id"), *body.ProjectID))
	}
	if body.Name == nil {
		problems = append(problems, missingField("body", "name"))
	}
	if body.ChannelType != nil && !containsString(channelTypes, *body.ChannelType) {
		problems = append(problems, enumField(bodyLoc("channel_type"), *body.ChannelType, channelTypes))
	}
	if len(problems) > 0 {
		writeFieldErrors(w, problems...)
		return
	}
	if !s.projectGuard(w, r, user, body.ProjectID, authz.ResourceSettings, authz.ActionAdminister) {
		return
	}
	channelType := "in_app"
	if body.ChannelType != nil {
		channelType = *body.ChannelType
	}
	isActive := true
	if body.IsActive != nil {
		isActive = *body.IsActive
	}
	channel, err := s.store.CreateNotificationChannel(r.Context(), s.poolQuerier(),
		*body.ProjectID, *body.Name, channelType, body.Target, isActive)
	if err != nil {
		writeDetail(w, http.StatusInternalServerError, "数据库错误", nil)
		return
	}
	writeJSON(w, http.StatusCreated, toChannelResponse(channel))
}

// updateNotificationChannel ports notifications.router.update_channel.
func (s *Server) updateNotificationChannel(w http.ResponseWriter, r *http.Request) {
	user, ok := s.requireUser(w, r)
	if !ok {
		return
	}
	channelID := r.PathValue("channelID")
	if !uuidPattern.MatchString(channelID) {
		writeFieldErrors(w, uuidField(pathLoc("channel_id"), channelID))
		return
	}
	channel, err := s.store.NotificationChannelByID(r.Context(), s.poolQuerier(), channelID)
	if errors.Is(err, store.ErrChannelNotFound) {
		writeDetail(w, http.StatusNotFound, "通知渠道不存在", nil)
		return
	}
	if err != nil {
		writeDetail(w, http.StatusInternalServerError, "数据库错误", nil)
		return
	}
	var body struct {
		Name        *string `json:"name"`
		ChannelType *string `json:"channel_type"`
		Target      *string `json:"target"`
		IsActive    *bool   `json:"is_active"`
	}
	raw := readBody(r)
	// An explicit null clears the nullable target column; a missing key keeps it.
	fields := map[string]json.RawMessage{}
	if err := json.Unmarshal(raw, &fields); err != nil {
		writeFieldErrors(w, malformedJSON(err))
		return
	}
	if err := json.Unmarshal(raw, &body); err != nil {
		writeFieldErrors(w, malformedJSON(err))
		return
	}
	_, setTarget := fields["target"]
	if body.ChannelType != nil && !containsString(channelTypes, *body.ChannelType) {
		writeFieldErrors(w, enumField(bodyLoc("channel_type"), *body.ChannelType, channelTypes))
		return
	}
	projectID := channel.ProjectID
	if !s.projectGuard(w, r, user, &projectID, authz.ResourceSettings, authz.ActionAdminister) {
		return
	}
	updated, err := s.store.UpdateNotificationChannel(r.Context(), s.poolQuerier(), channelID, store.ChannelUpdate{
		Name:        body.Name,
		ChannelType: body.ChannelType,
		SetTarget:   setTarget,
		Target:      body.Target,
		IsActive:    body.IsActive,
	})
	switch {
	case errors.Is(err, store.ErrChannelNotFound):
		writeDetail(w, http.StatusNotFound, "通知渠道不存在", nil)
		return
	case err != nil:
		writeDetail(w, http.StatusInternalServerError, "数据库错误", nil)
		return
	}
	writeJSON(w, http.StatusOK, toChannelResponse(updated))
}

// sendNotification ports notifications.router.send_notification.
func (s *Server) sendNotification(w http.ResponseWriter, r *http.Request) {
	user, ok := s.requireUser(w, r)
	if !ok {
		return
	}
	var body struct {
		ProjectID   *string `json:"project_id"`
		ChannelID   *string `json:"channel_id"`
		RecipientID *string `json:"recipient_id"`
		Title       *string `json:"title"`
		Message     *string `json:"message"`
	}
	if err := json.Unmarshal(readBody(r), &body); err != nil {
		writeFieldErrors(w, malformedJSON(err))
		return
	}
	problems := []fieldError{}
	for _, field := range []struct {
		name  string
		value *string
	}{
		{"project_id", body.ProjectID},
		{"title", body.Title},
		{"message", body.Message},
	} {
		if field.value == nil {
			problems = append(problems, missingField("body", field.name))
		}
	}
	if body.ProjectID != nil && !uuidPattern.MatchString(*body.ProjectID) {
		problems = append(problems, uuidField(bodyLoc("project_id"), *body.ProjectID))
	}
	if body.ChannelID != nil && !uuidPattern.MatchString(*body.ChannelID) {
		problems = append(problems, uuidField(bodyLoc("channel_id"), *body.ChannelID))
	}
	if body.RecipientID != nil && !uuidPattern.MatchString(*body.RecipientID) {
		problems = append(problems, uuidField(bodyLoc("recipient_id"), *body.RecipientID))
	}
	if len(problems) > 0 {
		writeFieldErrors(w, problems...)
		return
	}
	if !s.projectGuard(w, r, user, body.ProjectID, authz.ResourceSettings, authz.ActionAdminister) {
		return
	}
	ctx := r.Context()
	if body.RecipientID != nil && *body.RecipientID != user.ID {
		allowed, err := s.recipientAllowed(ctx, *body.ProjectID, *body.RecipientID)
		if err != nil {
			writeDetail(w, http.StatusInternalServerError, "数据库错误", nil)
			return
		}
		if !allowed {
			writeDetail(w, http.StatusBadRequest, "通知接收者不是项目成员", nil)
			return
		}
	}
	if body.ChannelID != nil {
		channel, err := s.store.NotificationChannelByID(ctx, s.poolQuerier(), *body.ChannelID)
		if err != nil || channel.ProjectID != *body.ProjectID {
			writeDetail(w, http.StatusBadRequest, "通知渠道不属于当前项目", nil)
			return
		}
	}
	item, err := s.store.CreateNotification(ctx, store.CreateNotificationParams{
		ProjectID:   *body.ProjectID,
		ChannelID:   body.ChannelID,
		RecipientID: body.RecipientID,
		Title:       *body.Title,
		Message:     *body.Message,
	})
	switch {
	case errors.Is(err, store.ErrOutboundDeliveryUnsupported):
		writeDetail(w, http.StatusNotImplemented, "该渠道类型的出站投递尚未移植（S9）", nil)
		return
	case errors.Is(err, store.ErrChannelNotFound):
		writeDetail(w, http.StatusBadRequest, "通知渠道不属于当前项目", nil)
		return
	case err != nil:
		writeDetail(w, http.StatusInternalServerError, "数据库错误", nil)
		return
	}
	writeJSON(w, http.StatusCreated, toNotificationResponse(item))
}

// recipientAllowed reports whether the recipient is a project member or owner.
func (s *Server) recipientAllowed(ctx context.Context, projectID, recipientID string) (bool, error) {
	var found *string
	err := s.poolQuerier().QueryRow(ctx,
		`SELECT user_id::text FROM project_members WHERE project_id = $1::uuid AND user_id = $2::uuid`,
		projectID, recipientID).Scan(&found)
	if err != nil && !errors.Is(err, pgx.ErrNoRows) {
		return false, err
	}
	if found != nil {
		return true, nil
	}
	var ownerID *string
	err = s.poolQuerier().QueryRow(ctx,
		`SELECT owner_id::text FROM projects WHERE id = $1::uuid AND owner_id = $2::uuid`,
		projectID, recipientID).Scan(&ownerID)
	if err != nil && !errors.Is(err, pgx.ErrNoRows) {
		return false, err
	}
	return ownerID != nil, nil
}

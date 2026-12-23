from django.db import transaction
from django.db.models import F
from rest_framework import viewsets
from rest_framework.decorators import action
from rest_framework.exceptions import ValidationError
from rest_framework.response import Response

from .models import Event, Reservation
from .serializers import EventSerializer, ReservationSerializer


class EventViewSet(viewsets.ModelViewSet):
    serializer_class = EventSerializer

    def get_queryset(self):
        queryset = Event.objects.all()
        status_param = self.request.query_params.get('status')
        venue_param = self.request.query_params.get('venue')
        if status_param:
            queryset = queryset.filter(status=status_param)
        if venue_param:
            queryset = queryset.filter(venue__icontains=venue_param)
        return queryset


def release_seats(reservation):
    """Cancel a confirmed reservation and return its seats to the event.

    Returns False if it was already cancelled, so seats are never restored twice.
    """
    with transaction.atomic():
        updated = Reservation.objects.filter(
            pk=reservation.pk, status='confirmed'
        ).update(status='cancelled')
        if not updated:
            return False
        Event.objects.filter(pk=reservation.event_id).update(
            available_seats=F('available_seats') + reservation.seats_reserved
        )
    return True


class ReservationViewSet(viewsets.ModelViewSet):
    serializer_class = ReservationSerializer

    def get_queryset(self):
        queryset = Reservation.objects.all()
        event_id = self.request.query_params.get('event_id')
        if event_id:
            if not event_id.isdecimal():
                raise ValidationError({'event_id': ['Must be an integer.']})
            queryset = queryset.filter(event_id=event_id)
        return queryset

    # detail=True means the URL is /reservations/{id}/cancel/
    @action(detail=True, methods=['post'])
    def cancel(self, request, pk=None):
        reservation = self.get_object()
        if not release_seats(reservation):
            return Response({'error': 'Already cancelled.'}, status=400)
        reservation.refresh_from_db()
        return Response(self.get_serializer(reservation).data)

    def perform_destroy(self, instance):
        # Deleting a confirmed reservation must also give its seats back.
        with transaction.atomic():
            release_seats(instance)
            instance.delete()

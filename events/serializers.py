from django.db import transaction
from django.db.models import F
from rest_framework import serializers

from .models import Event, Reservation


class EventSerializer(serializers.ModelSerializer):
    reservations_count = serializers.SerializerMethodField()

    class Meta:
        model = Event
        fields = ['id', 'title', 'venue', 'date', 'total_seats',
                  'available_seats', 'status', 'created_at', 'reservations_count']

    def get_reservations_count(self, obj):
        return obj.reservations.filter(status='confirmed').count()

    def validate(self, data):
        # On PATCH a field may be missing, so fall back to the saved value.
        available = data.get('available_seats', getattr(self.instance, 'available_seats', 0))
        total = data.get('total_seats', getattr(self.instance, 'total_seats', 0))
        if available > total:
            raise serializers.ValidationError('available_seats cannot exceed total_seats.')
        return data


class ReservationSerializer(serializers.ModelSerializer):
    class Meta:
        model = Reservation
        fields = ['id', 'event', 'attendee_name', 'attendee_email',
                  'seats_reserved', 'status', 'created_at']
        read_only_fields = ['status', 'created_at']

    def validate_seats_reserved(self, value):
        if value < 1:
            raise serializers.ValidationError('Must reserve at least 1 seat.')
        return value

    def validate(self, data):
        if self.instance is not None:
            # Seats were already deducted, so changing these would break the count.
            for field in ('event', 'seats_reserved'):
                if field in data and data[field] != getattr(self.instance, field):
                    raise serializers.ValidationError(
                        f'{field} cannot be changed. Cancel and create a new reservation.'
                    )
            return data

        event = data.get('event')
        if event.status not in ('upcoming', 'ongoing'):
            raise serializers.ValidationError(
                f'Cannot reserve seats for a {event.status} event.'
            )
        if data.get('seats_reserved', 0) > event.available_seats:
            raise serializers.ValidationError(
                f'Only {event.available_seats} seat(s) available.'
            )
        return data

    def create(self, validated_data):
        event = validated_data['event']
        seats = validated_data['seats_reserved']

        # Both writes succeed or fail together.
        with transaction.atomic():
            # Check and deduct in one query, so two users cannot both take the last seat.
            updated = Event.objects.filter(
                pk=event.pk, available_seats__gte=seats
            ).update(available_seats=F('available_seats') - seats)
            if not updated:
                event.refresh_from_db()
                raise serializers.ValidationError({
                    'non_field_errors': [f'Only {event.available_seats} seat(s) available.']
                })
            return Reservation.objects.create(**validated_data)

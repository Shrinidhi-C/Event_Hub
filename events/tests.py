from rest_framework.exceptions import ValidationError
from rest_framework.test import APITestCase

from .models import Event, Reservation
from .serializers import ReservationSerializer


class EventHubTests(APITestCase):
    def setUp(self):
        self.event = self.make_event()

    def make_event(self, **kwargs):
        fields = {
            'title': 'PyCon India 2025',
            'venue': 'NIMHANS Convention Centre, Bangalore',
            'date': '2025-09-20',
            'total_seats': 5,
            'available_seats': 5,
        }
        fields.update(kwargs)
        return Event.objects.create(**fields)

    def payload(self, **kwargs):
        body = {
            'event': self.event.pk,
            'attendee_name': 'Priya Sharma',
            'attendee_email': 'priya@example.com',
            'seats_reserved': 2,
        }
        body.update(kwargs)
        return body

    def reserve(self, **kwargs):
        return self.client.post('/api/reservations/', self.payload(**kwargs), format='json')

    def assertSeats(self, expected):
        self.event.refresh_from_db()
        self.assertEqual(self.event.available_seats, expected)

    # ---------- Events ----------

    def test_create_event(self):
        r = self.client.post('/api/events/', {
            'title': 'DjangoCon', 'venue': 'Pune', 'date': '2025-10-01',
            'total_seats': 500, 'available_seats': 500, 'status': 'upcoming',
        }, format='json')
        self.assertEqual(r.status_code, 201)
        self.assertEqual(r.json()['reservations_count'], 0)

    def test_available_cannot_exceed_total(self):
        r = self.client.post('/api/events/', {
            'title': 'X', 'venue': 'Y', 'date': '2025-10-01',
            'total_seats': 5, 'available_seats': 6,
        }, format='json')
        self.assertEqual(r.status_code, 400)
        self.assertEqual(r.json(), {
            'non_field_errors': ['available_seats cannot exceed total_seats.']})

    def test_partial_event_update(self):
        url = f'/api/events/{self.event.pk}/'
        self.assertEqual(
            self.client.patch(url, {'available_seats': 3}, format='json').status_code, 200)
        self.assertEqual(
            self.client.patch(url, {'total_seats': 2}, format='json').status_code, 400)

    def test_list_and_filter_events(self):
        self.make_event(title='Old', venue='Delhi', status='completed')
        self.assertEqual(len(self.client.get('/api/events/').json()), 2)
        by_status = self.client.get('/api/events/?status=completed').json()
        self.assertEqual([e['title'] for e in by_status], ['Old'])
        by_venue = self.client.get('/api/events/?venue=bangalore').json()
        self.assertEqual([e['id'] for e in by_venue], [self.event.pk])

    # ---------- Reservations ----------

    def test_reserve_deducts_seats(self):
        r = self.reserve()
        self.assertEqual(r.status_code, 201)
        self.assertEqual(r.json()['status'], 'confirmed')
        self.assertSeats(3)
        event = self.client.get(f'/api/events/{self.event.pk}/').json()
        self.assertEqual(event['reservations_count'], 1)

    def test_overbooking(self):
        self.reserve(seats_reserved=4)
        r = self.reserve(seats_reserved=2)
        self.assertEqual(r.status_code, 400)
        self.assertEqual(r.json(), {'non_field_errors': ['Only 1 seat(s) available.']})
        self.assertSeats(1)

    def test_last_seat_validated_twice_is_sold_once(self):
        """Two requests both pass validation before either one saves."""
        body = self.payload(seats_reserved=5)
        first, second = (ReservationSerializer(data=body) for _ in range(2))
        first.is_valid(raise_exception=True)
        second.is_valid(raise_exception=True)
        first.save()
        with self.assertRaises(ValidationError):
            second.save()
        self.assertSeats(0)
        self.assertEqual(Reservation.objects.count(), 1)

    def test_zero_seats_rejected(self):
        r = self.reserve(seats_reserved=0)
        self.assertEqual(r.status_code, 400)
        self.assertEqual(r.json(), {'seats_reserved': ['Must reserve at least 1 seat.']})

    def test_closed_events_rejected(self):
        for status in ('completed', 'cancelled'):
            Event.objects.filter(pk=self.event.pk).update(status=status)
            r = self.reserve()
            self.assertEqual(r.status_code, 400)
            self.assertEqual(r.json(), {
                'non_field_errors': [f'Cannot reserve seats for a {status} event.']})

    def test_cancel_restores_seats_once(self):
        url = f"/api/reservations/{self.reserve().json()['id']}/cancel/"
        r = self.client.post(url)
        self.assertEqual(r.status_code, 200)
        self.assertEqual(r.json()['status'], 'cancelled')
        self.assertSeats(5)
        r = self.client.post(url)
        self.assertEqual(r.status_code, 400)
        self.assertEqual(r.json(), {'error': 'Already cancelled.'})
        self.assertSeats(5)

    def test_delete_restores_seats_only_if_confirmed(self):
        url = f"/api/reservations/{self.reserve().json()['id']}/"
        self.assertEqual(self.client.delete(url).status_code, 204)
        self.assertSeats(5)
        url = f"/api/reservations/{self.reserve().json()['id']}/"
        self.client.post(f'{url}cancel/')
        self.assertEqual(self.client.delete(url).status_code, 204)
        self.assertSeats(5)

    def test_update_reservation(self):
        url = f"/api/reservations/{self.reserve().json()['id']}/"
        r = self.client.patch(url, {'attendee_name': 'Priya S'}, format='json')
        self.assertEqual(r.status_code, 200)
        r = self.client.patch(url, {'seats_reserved': 4}, format='json')
        self.assertEqual(r.status_code, 400)
        self.assertSeats(3)

    def test_filter_reservations_by_event(self):
        other = self.make_event(title='Other')
        self.reserve()
        self.reserve(event=other.pk)
        rows = self.client.get(f'/api/reservations/?event_id={other.pk}').json()
        self.assertEqual([row['event'] for row in rows], [other.pk])
        self.assertEqual(self.client.get('/api/reservations/?event_id=abc').status_code, 400)

    # ---------- Middleware ----------

    def test_requests_are_logged(self):
        with self.assertLogs('events.middleware', level='INFO') as logs:
            self.client.get('/api/events/')
        self.assertIn('GET /api/events/ - 200 - ', logs.output[0])

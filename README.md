# EventHub

A backend API for a simplified event ticketing platform. Users can browse events, reserve seats and cancel reservations. Built with Django and Django REST Framework (DRF).

## How to run

Requires Python 3.12 or newer. Run these from the folder that contains `manage.py`.

```bash
# 1. Create and activate a virtual environment
python -m venv venv
venv\Scripts\activate          # Windows
# source venv/bin/activate     # macOS / Linux

# 2. Install dependencies
pip install -r requirements.txt

# 3. Create the database
python manage.py migrate

# 4. Start the server
python manage.py runserver
```

The API is at `http://127.0.0.1:8000/api/`. Run the tests with `python manage.py test`.

## Project structure

```
eventhub/
├── manage.py
├── requirements.txt
├── db.sqlite3             # created by migrate, not committed
├── eventhub/
│   ├── settings.py        # apps, middleware and logging config
│   └── urls.py            # includes events.urls under /api/
└── events/
    ├── models.py          # Event, Reservation
    ├── serializers.py     # validation and seat deduction
    ├── views.py           # ViewSets, filters, cancel action
    ├── urls.py            # DefaultRouter
    ├── middleware.py      # RequestLoggingMiddleware
    ├── tests.py
    └── migrations/
```

## Endpoints

### Events

| Method | URL | Description |
|--------|-----|-------------|
| GET | `/api/events/` | List all events, ordered by date |
| GET | `/api/events/?status=upcoming` | Filter events by status |
| GET | `/api/events/?venue=bangalore` | Filter events by venue (partial match, ignores case) |
| POST | `/api/events/` | Create an event |
| GET | `/api/events/{id}/` | Get one event |
| PUT / PATCH | `/api/events/{id}/` | Update an event |
| DELETE | `/api/events/{id}/` | Delete an event and its reservations |

Event `status` is one of `upcoming`, `ongoing`, `completed`, `cancelled`. Responses include `reservations_count`, the number of confirmed reservations.

### Reservations

| Method | URL | Description |
|--------|-----|-------------|
| GET | `/api/reservations/` | List all reservations, newest first |
| GET | `/api/reservations/?event_id=1` | Filter reservations by event |
| POST | `/api/reservations/` | Reserve seats and deduct them from the event |
| GET | `/api/reservations/{id}/` | Get one reservation |
| PUT / PATCH | `/api/reservations/{id}/` | Update attendee details (event and seat count cannot change) |
| DELETE | `/api/reservations/{id}/` | Delete a reservation; seats are restored if it was confirmed |
| POST | `/api/reservations/{id}/cancel/` | Cancel a reservation and restore its seats |

## Sample requests

In Postman, set the body to **raw → JSON**. The IDs below assume an empty database.

**1. Create an event** — `POST /api/events/`

```json
{
  "title": "PyCon India 2025",
  "venue": "NIMHANS Convention Centre, Bangalore",
  "date": "2025-09-20",
  "total_seats": 3,
  "available_seats": 3,
  "status": "upcoming"
}
```

Returns `201`. It has only 3 seats, so overbooking is easy to test.

**2. Reserve seats** — `POST /api/reservations/`

```json
{
  "event": 1,
  "attendee_name": "Priya Sharma",
  "attendee_email": "priya@example.com",
  "seats_reserved": 2
}
```

Returns `201` with `"status": "confirmed"`. The event now has 1 seat available.

**3. Overbook** — send request 2 again

Returns `400`:

```json
{ "non_field_errors": ["Only 1 seat(s) available."] }
```

**4. Cancel** — `POST /api/reservations/1/cancel/` with no body

Returns `200` with `"status": "cancelled"`. The event is back to 3 seats. Cancelling again returns `400` with `{"error": "Already cancelled."}`.

## Request logging

`RequestLoggingMiddleware` prints a line to the terminal for every request:

```
[2025-03-30 10:00:00,000] INFO events.middleware: POST /api/reservations/ - 201 - 0.02s
```

## Postman screenshots

- Successful reservation (201 Created)

Event creation: ```curl -X POST 'http://127.0.0.1:8000/api/events/' -H 'Content-Type: application/json' -d '{"title":"PyCon India 2025","venue":"NIMHANS Convention Centre, Bangalore","date":"2025-09-20","total_seats":3,"available_seats":3,"status":"upcoming"}'```


<img width="1000" height="600" alt="image" src="https://github.com/user-attachments/assets/d6f7c0d8-a39e-4eca-a5d4-81d5d1b15f0e" />

Reserve Seats: ```curl -X POST 'http://127.0.0.1:8000/api/reservations/' -H 'Content-Type: application/json' -d '{"event":1,"attendee_name":"Priya Sharma","attendee_email":"priya@example.com","seats_reserved":2}'```


<img width="1000" height="600" alt="image" src="https://github.com/user-attachments/assets/a88ef6ff-5551-4baa-ae7a-935a2e3edb9e" />

- Overbooking failure (400 Bad Request)


<img width="1000" height="600" alt="image" src="https://github.com/user-attachments/assets/51709c32-e99d-4d3a-ab1a-92afb025d321" />

  
- Successful cancellation
 ```curl -X POST 'http://127.0.0.1:8000/api/reservations/1/cancel/'```

<img width="1000" height="600" alt="image" src="https://github.com/user-attachments/assets/57c3ae2c-11a3-4f87-b770-739f20bd3f0b" />


## Design decision

**Seats are checked and deducted in a single database query.**

The simple approach reads `available_seats`, subtracts in Python and saves. If two users request the last seat together, both can read `1`, both pass validation and both get a reservation.

Instead, `ReservationSerializer.create()` runs one `UPDATE` that only matches if enough seats are left (`available_seats__gte=seats`) and subtracts using `F('available_seats')`. The second request matches no row and gets a `400`. The update and the new reservation are wrapped in `transaction.atomic()`, so seats are never deducted without a reservation being saved. Cancelling works the same way, so seats cannot be restored twice.

The check in `validate()` is still there, because it gives a clear error in the normal case before anything is written.

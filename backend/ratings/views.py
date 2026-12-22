from rest_framework import status
from rest_framework.decorators import api_view, permission_classes
from rest_framework.permissions import IsAuthenticated
from rest_framework.response import Response

from accounts.serializers import RatingSerializer
from ratings.models import Rating


@api_view(['GET', 'POST'])
@permission_classes([IsAuthenticated])
def ratings_list_create(request):
    if request.method == 'GET':
        ratings = Rating.objects.filter(user=request.user)
        return Response({'results': RatingSerializer(ratings, many=True).data})

    serializer = RatingSerializer(data=request.data)
    if not serializer.is_valid():
        return Response(serializer.errors, status=status.HTTP_400_BAD_REQUEST)

    # A score-only update must not erase metadata saved with a previous rating.
    data = serializer.validated_data
    rating, _ = Rating.objects.update_or_create(
        user=request.user,
        movie_id=data['movie_id'],
        defaults={key: data[key] for key in ('title', 'genres', 'poster_url', 'score') if key in data},
    )
    return Response(RatingSerializer(rating).data, status=status.HTTP_201_CREATED)


@api_view(['GET', 'DELETE'])
@permission_classes([IsAuthenticated])
def rating_detail(request, movie_id):
    try:
        rating = Rating.objects.get(user=request.user, movie_id=movie_id)
    except Rating.DoesNotExist:
        if request.method == 'GET':
            return Response({'rated': False})
        return Response({'error': 'Rating not found.'}, status=status.HTTP_404_NOT_FOUND)

    if request.method == 'GET':
        data = RatingSerializer(rating).data
        data['rated'] = True
        return Response(data)

    rating.delete()
    return Response(status=status.HTTP_204_NO_CONTENT)
